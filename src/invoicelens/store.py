"""SQLite storage: extraction results, page images, invoice rows for exact queries, and text chunks with
embeddings and a full-text index for RAG.

Everything lives in INVOICELENS_DATA_DIR (default ~/.invoicelens).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from .models import BBox, ExtractionResult, Page

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    id TEXT PRIMARY KEY, filename TEXT, sha256 TEXT UNIQUE, created_at REAL, pages INTEGER,
    needs_review INTEGER, review_status TEXT, result_json TEXT);
CREATE TABLE IF NOT EXISTS invoices (
    doc_id TEXT PRIMARY KEY REFERENCES documents(id), invoice_number TEXT, invoice_date TEXT,
    seller_name TEXT, seller_gstin TEXT, buyer_name TEXT, buyer_gstin TEXT, currency TEXT,
    subtotal REAL, cgst REAL, sgst REAL, igst REAL, total REAL);
CREATE TABLE IF NOT EXISTS line_items (
    doc_id TEXT REFERENCES documents(id), idx INTEGER, description TEXT, hsn_sac TEXT,
    quantity REAL, unit_price REAL, amount REAL);
CREATE TABLE IF NOT EXISTS chunks (
    id INTEGER PRIMARY KEY, doc_id TEXT REFERENCES documents(id), page INTEGER, kind TEXT, text TEXT,
    bbox_json TEXT, embedding BLOB);
CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(text);
"""

INVOICE_COLUMNS = ["invoice_number", "invoice_date", "seller_name", "seller_gstin", "buyer_name", "buyer_gstin",
                   "currency", "subtotal", "cgst", "sgst", "igst", "total"]
_STOPWORDS = {"the", "a", "an", "of", "to", "in", "on", "for", "and", "or", "is", "are", "was", "what", "which",
              "how", "much", "many", "did", "do", "we", "our", "us", "from", "with", "by", "any", "me", "show"}


@dataclass
class Chunk:
    doc_id: str
    page: int | None
    kind: str  # "summary" (one per invoice) or "page" (text from the page)
    text: str
    bbox: BBox | None = None
    id: int | None = None


def file_sha256(path: str | Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class Store:
    def __init__(self, data_dir: str | Path | None = None):
        self.dir = Path(data_dir or os.environ.get("INVOICELENS_DATA_DIR") or "~/.invoicelens").expanduser()
        (self.dir / "pages").mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.dir / "invoicelens.db", check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.Lock()
        with self.lock:
            self.db.executescript(SCHEMA)

    # ------------------------------------------------------------ documents

    def find_by_hash(self, sha256: str) -> str | None:
        row = self.db.execute("SELECT id FROM documents WHERE sha256 = ?", (sha256,)).fetchone()
        return row["id"] if row else None

    def save(self, result: ExtractionResult, pages: list[Page], filename: str, sha256: str) -> str:
        doc_id = uuid.uuid4().hex[:12]
        result = result.model_copy(update={"document_id": doc_id})
        page_dir = self.dir / "pages" / doc_id
        page_dir.mkdir(parents=True, exist_ok=True)
        for page in pages:
            page.image.save(page_dir / f"{page.number}.png", optimize=True)
        inv = result.invoice
        with self.lock, self.db:
            self.db.execute(
                "INSERT INTO documents VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (doc_id, filename, sha256, time.time(), len(pages), int(result.needs_review),
                 "pending" if result.needs_review else "not_needed", result.model_dump_json()))
            self.db.execute(f"INSERT INTO invoices VALUES (?, {', '.join('?' * len(INVOICE_COLUMNS))})",
                            (doc_id, *(getattr(inv, c) for c in INVOICE_COLUMNS)))
            self.db.executemany("INSERT INTO line_items VALUES (?, ?, ?, ?, ?, ?, ?)",
                                [(doc_id, i, it.description, it.hsn_sac, it.quantity, it.unit_price, it.amount)
                                 for i, it in enumerate(inv.line_items)])
        return doc_id

    def get(self, doc_id: str) -> ExtractionResult | None:
        row = self.db.execute("SELECT result_json FROM documents WHERE id = ?", (doc_id,)).fetchone()
        return ExtractionResult.model_validate_json(row["result_json"]) if row else None

    def list_documents(self, needs_review: bool | None = None) -> list[dict[str, Any]]:
        sql = ("SELECT d.id, d.filename, d.created_at, d.pages, d.needs_review, d.review_status, i.invoice_number, "
               "i.invoice_date, i.seller_name, i.total, i.currency FROM documents d JOIN invoices i ON i.doc_id = d.id")
        if needs_review is not None:
            sql += " WHERE d.review_status = 'pending'" if needs_review else " WHERE d.review_status != 'pending'"
        return [dict(r) for r in self.db.execute(sql + " ORDER BY d.created_at DESC")]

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
        return [r[0] for r in self.db.execute("SELECT DISTINCT seller_name FROM invoices WHERE seller_name NOTNULL")]

    def buyer_names(self) -> list[str]:
        return [r[0] for r in self.db.execute("SELECT DISTINCT buyer_name FROM invoices WHERE buyer_name NOTNULL")]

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
        return [dict(r) for r in self.db.execute(sql + " ORDER BY invoice_date", args)]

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

    def chunks(self, ids: list[int]) -> list[Chunk]:
        if not ids:
            return []
        rows = {r["id"]: r for r in self.db.execute(
            f"SELECT * FROM chunks WHERE id IN ({', '.join('?' * len(ids))})", ids)}
        return [self._chunk(rows[i]) for i in ids if i in rows]

    def summary_chunks(self, doc_ids: list[str]) -> list[Chunk]:
        if not doc_ids:
            return []
        rows = self.db.execute(f"SELECT * FROM chunks WHERE kind = 'summary' AND doc_id IN "
                               f"({', '.join('?' * len(doc_ids))})", doc_ids)
        return [self._chunk(r) for r in rows]

    @staticmethod
    def _chunk(r: sqlite3.Row) -> Chunk:
        bbox = BBox.model_validate_json(r["bbox_json"]) if r["bbox_json"] else None
        return Chunk(doc_id=r["doc_id"], page=r["page"], kind=r["kind"], text=r["text"], bbox=bbox, id=r["id"])

    def keyword_search(self, query: str, k: int = 20) -> list[int]:
        """BM25 over chunk text. The query is reduced to quoted words, so FTS syntax in it can't do anything."""
        tokens = [t for t in re.findall(r"[a-z0-9]+", query.lower()) if t not in _STOPWORDS]
        if not tokens:
            return []
        fts_query = " OR ".join(f'"{t}"' for t in tokens)
        rows = self.db.execute("SELECT rowid FROM chunks_fts WHERE chunks_fts MATCH ? ORDER BY bm25(chunks_fts) "
                               "LIMIT ?", (fts_query, k))
        return [r[0] for r in rows]

    def vector_search(self, vector: list[float], k: int = 20, min_score: float = 0.2) -> list[int]:
        rows = self.db.execute("SELECT id, embedding FROM chunks WHERE embedding IS NOT NULL").fetchall()
        if not rows:
            return []
        matrix = np.stack([np.frombuffer(r["embedding"], dtype=np.float32) for r in rows])
        q = np.asarray(vector, dtype=np.float32)
        scores = matrix @ q / (np.linalg.norm(matrix, axis=1) * np.linalg.norm(q) + 1e-9)
        order = np.argsort(-scores)[:k]
        return [int(rows[i]["id"]) for i in order if scores[i] >= min_score]

    def stats(self) -> dict[str, Any]:
        one = self.db.execute
        return {"documents": one("SELECT COUNT(*) FROM documents").fetchone()[0],
                "pending_review": one("SELECT COUNT(*) FROM documents WHERE review_status = 'pending'").fetchone()[0],
                "chunks": one("SELECT COUNT(*) FROM chunks").fetchone()[0],
                "embedded_chunks": one("SELECT COUNT(*) FROM chunks WHERE embedding IS NOT NULL").fetchone()[0]}


def to_json(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, indent=2, default=str)
