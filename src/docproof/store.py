"""SQLite storage: extraction results, page images, rows for exact queries (invoices, line items, bank statements
and their transactions), custom field values, and text chunks with embeddings and a full-text index for RAG.

Everything lives in DOCPROOF_DATA_DIR (default ~/.docproof).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sqlite3
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from .models import BBox, ExtractionResult, Page, Word

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    id TEXT PRIMARY KEY, filename TEXT, sha256 TEXT UNIQUE, created_at REAL, pages INTEGER,
    needs_review INTEGER, review_status TEXT, result_json TEXT, doc_type TEXT DEFAULT 'invoice', title TEXT);
CREATE TABLE IF NOT EXISTS invoices (
    doc_id TEXT PRIMARY KEY REFERENCES documents(id), invoice_number TEXT, invoice_date TEXT,
    seller_name TEXT, seller_gstin TEXT, buyer_name TEXT, buyer_gstin TEXT, currency TEXT,
    subtotal REAL, cgst REAL, sgst REAL, igst REAL, total REAL);
CREATE TABLE IF NOT EXISTS line_items (
    doc_id TEXT REFERENCES documents(id), idx INTEGER, description TEXT, hsn_sac TEXT,
    quantity REAL, unit_price REAL, amount REAL);
CREATE TABLE IF NOT EXISTS statements (
    doc_id TEXT PRIMARY KEY REFERENCES documents(id), bank_name TEXT, account_holder TEXT, account_number TEXT,
    period_start TEXT, period_end TEXT, currency TEXT, opening_balance REAL, closing_balance REAL);
CREATE TABLE IF NOT EXISTS transactions (
    doc_id TEXT REFERENCES documents(id), idx INTEGER, date TEXT, description TEXT, debit REAL, credit REAL,
    balance REAL);
CREATE TABLE IF NOT EXISTS field_values (
    doc_id TEXT REFERENCES documents(id), field_set TEXT, name TEXT, value_json TEXT, quote TEXT, page INTEGER,
    status TEXT, bbox_json TEXT, created_at REAL, PRIMARY KEY (doc_id, field_set, name));
CREATE TABLE IF NOT EXISTS chunks (
    id INTEGER PRIMARY KEY, doc_id TEXT REFERENCES documents(id), page INTEGER, kind TEXT, text TEXT,
    bbox_json TEXT, embedding BLOB);
CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(text);
CREATE TABLE IF NOT EXISTS corrections (
    id INTEGER PRIMARY KEY, doc_id TEXT REFERENCES documents(id), path TEXT, old_value TEXT, new_value TEXT,
    created_at REAL, note TEXT);
"""

STATEMENT_COLUMNS = ["bank_name", "account_holder", "account_number", "period_start", "period_end", "currency",
                     "opening_balance", "closing_balance"]
INVOICE_COLUMNS = ["invoice_number", "invoice_date", "seller_name", "seller_gstin", "buyer_name", "buyer_gstin",
                   "currency", "subtotal", "cgst", "sgst", "igst", "total"]
_STOPWORDS = {"the", "a", "an", "of", "to", "in", "on", "for", "and", "or", "is", "are", "was", "what", "which",
              "how", "much", "many", "did", "do", "we", "our", "us", "from", "with", "by", "any", "me", "show"}


@dataclass
class Chunk:
    doc_id: str
    page: int | None
    kind: str  # "summary" (one per document: its fields or overview) or "page" (text from the page)
    text: str
    bbox: BBox | None = None
    id: int | None = None


def file_sha256(path: str | Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class Store:
    def __init__(self, data_dir: str | Path | None = None):
        self.dir = Path(data_dir or os.environ.get("DOCPROOF_DATA_DIR") or "~/.docproof").expanduser()
        (self.dir / "pages").mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.dir / "docproof.db", check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        # One connection, shared by the web server's and the batch runners' threads. sqlite3 lets threads share
        # it but not use it at the same moment, so every read and write takes this lock.
        self.lock = threading.RLock()
        with self.lock:
            self.db.executescript(SCHEMA)
            self._migrate()

    def _read(self, sql: str, args: Any = ()) -> list[sqlite3.Row]:
        with self.lock:
            return self.db.execute(sql, args).fetchall()

    def _one(self, sql: str, args: Any = ()) -> sqlite3.Row | None:
        with self.lock:
            return self.db.execute(sql, args).fetchone()

    def _migrate(self) -> None:
        """Databases made before documents had types get the new columns; their documents are all invoices."""
        columns = {r["name"] for r in self._read("PRAGMA table_info(documents)")}
        with self.db:
            if "doc_type" not in columns:
                self.db.execute("ALTER TABLE documents ADD COLUMN doc_type TEXT DEFAULT 'invoice'")
            if "title" not in columns:
                self.db.execute("ALTER TABLE documents ADD COLUMN title TEXT")

    # ------------------------------------------------------------ documents

    def find_by_hash(self, sha256: str) -> str | None:
        row = self._one("SELECT id FROM documents WHERE sha256 = ?", (sha256,))
        return row["id"] if row else None

    def save(self, result: ExtractionResult, pages: list[Page], filename: str, sha256: str,
             source: str | Path | None = None) -> str:
        """Stores the result, each page as an image plus its words (so a correction can be found on the page and
        re-indexed later), and a copy of the original file (so reviewed invoices can become eval labels)."""
        doc_id = uuid.uuid4().hex[:12]
        result = result.model_copy(update={"document_id": doc_id, "review_status": None})
        page_dir = self.dir / "pages" / doc_id
        page_dir.mkdir(parents=True, exist_ok=True)
        for page in pages:
            page.image.save(page_dir / f"{page.number}.png", optimize=True)
            words = {"source": page.words_source, "words": [w.model_dump() for w in page.words]}
            (page_dir / f"{page.number}.words.json").write_text(json.dumps(words))
        if source is not None:
            shutil.copyfile(source, page_dir / f"original{Path(source).suffix.lower()}")
        with self.lock, self.db:
            self.db.execute(
                "INSERT INTO documents (id, filename, sha256, created_at, pages, needs_review, review_status, "
                "result_json, doc_type, title) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (doc_id, filename, sha256, time.time(), len(pages), int(result.needs_review),
                 "pending" if result.needs_review else "not_needed", result.model_dump_json(), result.doc_type,
                 result.title))
            self._write_rows(doc_id, result)
        return doc_id

    def _write_rows(self, doc_id: str, result: ExtractionResult) -> None:
        """The typed data as rows, for exact queries and export."""
        for table in ("invoices", "line_items", "statements", "transactions"):
            self.db.execute(f"DELETE FROM {table} WHERE doc_id = ?", (doc_id,))
        if (inv := result.invoice) is not None and result.doc_type == "invoice":
            self.db.execute(f"INSERT INTO invoices VALUES (?, {', '.join('?' * len(INVOICE_COLUMNS))})",
                            (doc_id, *(getattr(inv, c) for c in INVOICE_COLUMNS)))
            self.db.executemany("INSERT INTO line_items VALUES (?, ?, ?, ?, ?, ?, ?)",
                                [(doc_id, i, it.description, it.hsn_sac, it.quantity, it.unit_price, it.amount)
                                 for i, it in enumerate(inv.line_items)])
        if (st := result.statement) is not None and result.doc_type == "bank_statement":
            self.db.execute(f"INSERT INTO statements VALUES (?, {', '.join('?' * len(STATEMENT_COLUMNS))})",
                            (doc_id, *(getattr(st, c) for c in STATEMENT_COLUMNS)))
            self.db.executemany("INSERT INTO transactions VALUES (?, ?, ?, ?, ?, ?, ?)",
                                [(doc_id, i, t.date, t.description, t.debit, t.credit, t.balance)
                                 for i, t in enumerate(st.transactions)])

    def update(self, doc_id: str, result: ExtractionResult, review_status: str,
               changes: list[tuple[str, Any, Any]], note: str | None = None) -> None:
        """Replace a document's result after a correction, and record each change (path, old value, new value)."""
        result = result.model_copy(update={"review_status": None})
        now = time.time()
        with self.lock, self.db:
            self.db.execute("UPDATE documents SET needs_review = ?, review_status = ?, result_json = ?, title = ? "
                            "WHERE id = ?", (int(result.needs_review), review_status, result.model_dump_json(),
                                             result.title, doc_id))
            self._write_rows(doc_id, result)
            self.db.executemany(
                "INSERT INTO corrections (doc_id, path, old_value, new_value, created_at, note) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                [(doc_id, path, json.dumps(old), json.dumps(new), now, note) for path, old, new in changes])

    def get(self, doc_id: str) -> ExtractionResult | None:
        row = self._one("SELECT result_json, review_status FROM documents WHERE id = ?", (doc_id,))
        if not row:
            return None
        return ExtractionResult.model_validate_json(row["result_json"]).model_copy(
            update={"review_status": row["review_status"]})

    def document_info(self, doc_id: str) -> dict[str, Any] | None:
        row = self._one("SELECT id, filename, created_at, pages, review_status, doc_type, title FROM documents "
                        "WHERE id = ?", (doc_id,))
        return dict(row) if row else None

    def load_pages(self, doc_id: str) -> list[Page] | None:
        """The stored pages with their words, or None for documents stored before words were kept."""
        info = self.document_info(doc_id)
        if info is None or not re.fullmatch(r"[0-9a-f]{12}", doc_id):
            return None
        pages = []
        for n in range(1, info["pages"] + 1):
            words_file = self.dir / "pages" / doc_id / f"{n}.words.json"
            if not words_file.exists():
                return None
            data = json.loads(words_file.read_text())
            pages.append(Page(number=n, image=Image.open(self.dir / "pages" / doc_id / f"{n}.png"),
                              words=[Word.model_validate(w) for w in data["words"]], words_source=data["source"]))
        return pages

    def original_file(self, doc_id: str) -> Path | None:
        if not re.fullmatch(r"[0-9a-f]{12}", doc_id):
            return None
        return next((self.dir / "pages" / doc_id).glob("original.*"), None)

    def corrections(self, doc_id: str | None = None) -> list[dict[str, Any]]:
        sql, args = "SELECT * FROM corrections", []
        if doc_id:
            sql, args = sql + " WHERE doc_id = ?", [doc_id]
        rows = self._read(sql + " ORDER BY id", args)
        return [{**dict(r), "old_value": json.loads(r["old_value"]), "new_value": json.loads(r["new_value"])}
                for r in rows]

    def line_item_rows(self) -> list[dict[str, Any]]:
        return [dict(r) for r in self._read("SELECT * FROM line_items ORDER BY doc_id, idx")]

    def invoice_rows(self, before: float | None = None) -> list[dict[str, Any]]:
        """Invoices that weren't rejected, oldest first (for the duplicate check)."""
        sql, args = ("SELECT i.*, d.created_at, d.review_status FROM invoices i JOIN documents d ON d.id = i.doc_id "
                     "WHERE d.review_status != 'rejected'"), []
        if before is not None:
            sql, args = sql + " AND d.created_at < ?", [before]
        return [dict(r) for r in self._read(sql + " ORDER BY d.created_at", args)]

    def list_documents(self, needs_review: bool | None = None, doc_type: str | None = None) -> list[dict[str, Any]]:
        """Every document, newest first. Invoice columns are null for other types."""
        sql = ("SELECT d.id, d.filename, d.created_at, d.pages, d.needs_review, d.review_status, d.doc_type, "
               "d.title, i.invoice_number, i.invoice_date, i.seller_name, i.total, i.currency "
               "FROM documents d LEFT JOIN invoices i ON i.doc_id = d.id WHERE 1 = 1")
        args: list[Any] = []
        if needs_review is not None:
            sql += " AND d.review_status = 'pending'" if needs_review else " AND d.review_status != 'pending'"
        if doc_type is not None:
            sql, args = sql + " AND d.doc_type = ?", [doc_type]
        return [dict(r) for r in self._read(sql + " ORDER BY d.created_at DESC", args)]

    def transaction_rows(self, doc_id: str | None = None) -> list[dict[str, Any]]:
        sql, args = "SELECT * FROM transactions", []
        if doc_id:
            sql, args = sql + " WHERE doc_id = ?", [doc_id]
        return [dict(r) for r in self._read(sql + " ORDER BY doc_id, idx", args)]

    # ------------------------------------------------------------ custom fields

    def save_field_values(self, doc_id: str, field_set: str, values: list[dict[str, Any]]) -> None:
        """Replace one document's values for one field set. Each value: name, value, quote, page, status, bbox."""
        now = time.time()
        with self.lock, self.db:
            self.db.execute("DELETE FROM field_values WHERE doc_id = ? AND field_set = ?", (doc_id, field_set))
            self.db.executemany(
                "INSERT INTO field_values VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [(doc_id, field_set, v["name"], json.dumps(v["value"]), v.get("quote"), v.get("page"), v["status"],
                  v["bbox"].model_dump_json() if v.get("bbox") else None, now) for v in values])

    def field_values(self, field_set: str | None = None, doc_ids: list[str] | None = None) -> list[dict[str, Any]]:
        sql, args = "SELECT * FROM field_values WHERE 1 = 1", []
        if field_set:
            sql, args = sql + " AND field_set = ?", [field_set]
        if doc_ids is not None:
            sql += f" AND doc_id IN ({', '.join('?' * len(doc_ids))})"
            args += doc_ids
        rows = self._read(sql + " ORDER BY created_at, doc_id, rowid", args)  # rowid: the field set's order
        return [{**dict(r), "value": json.loads(r["value_json"]),
                 "bbox": BBox.model_validate_json(r["bbox_json"]) if r["bbox_json"] else None} for r in rows]

    def set_review(self, doc_id: str, status: str) -> bool:
        if status not in ("approved", "rejected", "pending"):
            raise ValueError("status must be approved, rejected or pending")
        with self.lock, self.db:
            return self.db.execute("UPDATE documents SET review_status = ? WHERE id = ?",
                                   (status, doc_id)).rowcount > 0

    def page_image(self, doc_id: str, page: int) -> Path | None:
        if not re.fullmatch(r"[0-9a-f]{12}", doc_id):  # the id becomes part of a path: allow nothing else
            return None
        path = self.dir / "pages" / doc_id / f"{int(page)}.png"
        return path if path.exists() else None

    # ------------------------------------------------------------ exact queries (for aggregate questions)

    def seller_names(self) -> list[str]:
        return [r[0] for r in self._read("SELECT DISTINCT seller_name FROM invoices WHERE seller_name NOTNULL")]

    def buyer_names(self) -> list[str]:
        return [r[0] for r in self._read("SELECT DISTINCT buyer_name FROM invoices WHERE buyer_name NOTNULL")]

    def query_invoices(self, sellers: list[str] | None = None, buyers: list[str] | None = None,
                       date_from: str | None = None, date_to: str | None = None) -> list[dict[str, Any]]:
        """Parameterized SQL only: the model chooses filter values, never SQL."""
        sql, args = "SELECT * FROM invoices WHERE 1 = 1", []
        for column, names in (("seller_name", sellers), ("buyer_name", buyers)):
            if names is not None:
                sql += f" AND {column} IN ({', '.join('?' * len(names))})"
                args += names
        if date_from:
            sql += " AND invoice_date >= ?"
            args.append(date_from)
        if date_to:
            sql += " AND invoice_date <= ?"
            args.append(date_to)
        return [dict(r) for r in self._read(sql + " ORDER BY invoice_date", args)]

    # ------------------------------------------------------------ chunks for RAG

    def add_chunks(self, chunks: list[Chunk], embeddings: list[list[float]] | None) -> list[int]:
        ids = []
        with self.lock, self.db:
            for i, chunk in enumerate(chunks):
                blob = np.asarray(embeddings[i], dtype=np.float32).tobytes() if embeddings else None
                cur = self.db.execute(
                    "INSERT INTO chunks (doc_id, page, kind, text, bbox_json, embedding) VALUES (?, ?, ?, ?, ?, ?)",
                    (chunk.doc_id, chunk.page, chunk.kind, chunk.text,
                     chunk.bbox.model_dump_json() if chunk.bbox else None, blob))
                self.db.execute("INSERT INTO chunks_fts (rowid, text) VALUES (?, ?)", (cur.lastrowid, chunk.text))
                ids.append(cur.lastrowid)
        return ids

    def delete_chunks(self, doc_id: str, kind: str | None = None) -> None:
        sql, args = "SELECT id FROM chunks WHERE doc_id = ?", [doc_id]
        if kind:
            sql, args = sql + " AND kind = ?", [doc_id, kind]
        with self.lock, self.db:
            ids = [r[0] for r in self.db.execute(sql, args)]
            self.db.executemany("DELETE FROM chunks_fts WHERE rowid = ?", [(i,) for i in ids])
            self.db.executemany("DELETE FROM chunks WHERE id = ?", [(i,) for i in ids])

    def chunks(self, ids: list[int]) -> list[Chunk]:
        if not ids:
            return []
        rows = {r["id"]: r for r in self._read(
            f"SELECT * FROM chunks WHERE id IN ({', '.join('?' * len(ids))})", ids)}
        return [self._chunk(rows[i]) for i in ids if i in rows]

    def document_chunks(self, doc_ids: list[str]) -> list[Chunk]:
        """Every chunk of these documents: each one's summary, then its pages in order."""
        if not doc_ids:
            return []
        rows = self._read(f"SELECT * FROM chunks WHERE doc_id IN ({', '.join('?' * len(doc_ids))}) "
                               "ORDER BY doc_id, kind != 'summary', page, id", doc_ids)
        order = {d: i for i, d in enumerate(doc_ids)}
        return sorted((self._chunk(r) for r in rows), key=lambda c: order[c.doc_id])

    def summary_chunks(self, doc_ids: list[str]) -> list[Chunk]:
        if not doc_ids:
            return []
        rows = self._read(f"SELECT * FROM chunks WHERE kind = 'summary' AND doc_id IN "
                               f"({', '.join('?' * len(doc_ids))})", doc_ids)
        return [self._chunk(r) for r in rows]

    @staticmethod
    def _chunk(r: sqlite3.Row) -> Chunk:
        bbox = BBox.model_validate_json(r["bbox_json"]) if r["bbox_json"] else None
        return Chunk(doc_id=r["doc_id"], page=r["page"], kind=r["kind"], text=r["text"], bbox=bbox, id=r["id"])

    def keyword_search(self, query: str, k: int = 20, doc_ids: list[str] | None = None) -> list[int]:
        """BM25 over chunk text. The query is reduced to quoted words, so FTS syntax in it can't do anything."""
        tokens = [t for t in re.findall(r"[a-z0-9]+", query.lower()) if t not in _STOPWORDS]
        if not tokens:
            return []
        fts_query = " OR ".join(f'"{t}"' for t in tokens)
        if doc_ids is None:
            rows = self._read("SELECT rowid FROM chunks_fts WHERE chunks_fts MATCH ? "
                                   "ORDER BY bm25(chunks_fts) LIMIT ?", (fts_query, k))
            return [r[0] for r in rows]
        allowed = {r[0] for r in self._read(
            f"SELECT id FROM chunks WHERE doc_id IN ({', '.join('?' * len(doc_ids))})", doc_ids)}
        rows = self._read("SELECT rowid FROM chunks_fts WHERE chunks_fts MATCH ? ORDER BY bm25(chunks_fts)",
                               (fts_query,))
        return [r[0] for r in rows if r[0] in allowed][:k]

    def vector_search(self, vector: list[float], k: int = 20, min_score: float = 0.2,
                      doc_ids: list[str] | None = None) -> list[int]:
        sql, args = "SELECT id, embedding FROM chunks WHERE embedding IS NOT NULL", []
        if doc_ids is not None:
            sql, args = sql + f" AND doc_id IN ({', '.join('?' * len(doc_ids))})", list(doc_ids)
        rows = self._read(sql, args)
        if not rows:
            return []
        matrix = np.stack([np.frombuffer(r["embedding"], dtype=np.float32) for r in rows])
        q = np.asarray(vector, dtype=np.float32)
        scores = matrix @ q / (np.linalg.norm(matrix, axis=1) * np.linalg.norm(q) + 1e-9)
        order = np.argsort(-scores)[:k]
        return [int(rows[i]["id"]) for i in order if scores[i] >= min_score]

    def stats(self) -> dict[str, Any]:
        one = self._one
        return {"documents": one("SELECT COUNT(*) FROM documents")[0],
                "pending_review": one("SELECT COUNT(*) FROM documents WHERE review_status = 'pending'")[0],
                "chunks": one("SELECT COUNT(*) FROM chunks")[0],
                "embedded_chunks": one("SELECT COUNT(*) FROM chunks WHERE embedding IS NOT NULL")[0],
                "corrections": one("SELECT COUNT(*) FROM corrections")[0]}


def to_json(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, indent=2, default=str)


def open_store(data_dir: str | Path | None = None) -> Store:
    """The store the settings ask for: SQLite, or with its search index in PostgreSQL (DOCPROOF_PG_URL)."""
    if os.environ.get("DOCPROOF_PG_URL"):
        from .pgstore import PgStore

        return PgStore(data_dir)
    return Store(data_dir)
