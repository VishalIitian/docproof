"""The search index in PostgreSQL with pgvector, for more documents than one SQLite file should hold.

Set DOCPROOF_PG_URL (postgresql://user:password@host/db) and the chunks go to PostgreSQL: vectors in an HNSW index
(approximate nearest neighbours by cosine distance), words in a full-text index. Documents, invoices and page images
stay in the data directory. Without it, everything stays in SQLite, where vector search compares the question with
every chunk: exact, and fine for thousands of chunks, but its time grows with each one.

Two differences from SQLite to know about:
- HNSW is approximate: it can miss a neighbour an exact search finds. evals/pgvector_bench.py measures how often.
- Keyword ranking is PostgreSQL's ts_rank_cd, not BM25: it doesn't weigh rare words more than common ones.

One database holds one data directory's index. Needs the `postgres` extra: uv sync --extra postgres
"""

from __future__ import annotations

import os
import re
import threading
from pathlib import Path
from typing import Any

import numpy as np
import psycopg
from pgvector import Vector
from pgvector.psycopg import register_vector
from psycopg.rows import dict_row

from .store import _STOPWORDS, Chunk, Store

EMBEDDING_DIM = 1536  # openai/text-embedding-3-small; set DOCPROOF_EMBEDDING_DIM for another model
EF_SEARCH = 100  # how many candidates HNSW looks at: higher finds more of the true neighbours and takes longer

SCHEMA = """
CREATE TABLE IF NOT EXISTS chunks (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY, doc_id TEXT NOT NULL, page INTEGER, kind TEXT NOT NULL,
    text TEXT NOT NULL, bbox_json TEXT, embedding vector({dim}),
    words tsvector GENERATED ALWAYS AS (to_tsvector('simple', text)) STORED);
CREATE INDEX IF NOT EXISTS chunks_doc ON chunks (doc_id);
CREATE INDEX IF NOT EXISTS chunks_words ON chunks USING gin (words);
CREATE INDEX IF NOT EXISTS chunks_embedding ON chunks USING hnsw (embedding vector_cosine_ops);
"""


class PgStore(Store):
    """A Store whose chunks live in PostgreSQL."""

    def __init__(self, data_dir: str | Path | None = None, url: str | None = None, dim: int | None = None):
        super().__init__(data_dir)
        self.dim = dim or int(os.environ.get("DOCPROOF_EMBEDDING_DIM") or EMBEDDING_DIM)
        self.pg_lock = threading.RLock()  # one connection, shared by the server's threads
        self.pg = psycopg.connect(url or os.environ["DOCPROOF_PG_URL"], autocommit=True, row_factory=dict_row)
        self.pg.execute("CREATE EXTENSION IF NOT EXISTS vector")
        register_vector(self.pg)
        self.pg.execute(SCHEMA.format(dim=int(self.dim)))
        have = self.pg.execute("SELECT atttypmod AS dim FROM pg_attribute WHERE attrelid = 'chunks'::regclass "
                               "AND attname = 'embedding'").fetchone()["dim"]
        if have != self.dim:
            raise ValueError(f"the index holds {have}-dimension embeddings, not {self.dim}: "
                             "use the same embedding model, or another database")
        # with a document filter, keep scanning the index until enough allowed chunks are found
        self.pg.execute("SET hnsw.iterative_scan = strict_order")
        self.pg.execute(f"SET hnsw.ef_search = {EF_SEARCH}")

    def _pg(self, sql: str, args: Any = ()) -> list[dict]:
        with self.pg_lock:
            return self.pg.execute(sql, args).fetchall()

    def add_chunks(self, chunks: list[Chunk], embeddings: list[list[float]] | None) -> list[int]:
        ids = []
        with self.pg_lock, self.pg.transaction():
            for i, c in enumerate(chunks):
                # PostgreSQL text can't hold a NUL character, and PDFs sometimes contain one
                row = self.pg.execute(
                    "INSERT INTO chunks (doc_id, page, kind, text, bbox_json, embedding) "
                    "VALUES (%s, %s, %s, %s, %s, %s) RETURNING id",
                    (c.doc_id, c.page, c.kind, c.text.replace("\0", ""), c.bbox.model_dump_json() if c.bbox else None,
                     Vector(embeddings[i]) if embeddings else None)).fetchone()
                ids.append(row["id"])
        return ids

    def delete_chunks(self, doc_id: str, kind: str | None = None) -> None:
        with self.pg_lock:
            self.pg.execute("DELETE FROM chunks WHERE doc_id = %s AND (%s::text IS NULL OR kind = %s)",
                            (doc_id, kind, kind))

    def chunks(self, ids: list[int]) -> list[Chunk]:
        rows = {r["id"]: r for r in self._pg("SELECT * FROM chunks WHERE id = ANY(%s)", (list(ids),))}
        return [self._chunk(rows[i]) for i in ids if i in rows]

    def document_chunks(self, doc_ids: list[str]) -> list[Chunk]:
        rows = self._pg("SELECT * FROM chunks WHERE doc_id = ANY(%s) "
                        "ORDER BY array_position(%s::text[], doc_id), kind != 'summary', page NULLS FIRST, id",
                        (list(doc_ids), list(doc_ids)))
        return [self._chunk(r) for r in rows]

    def summary_chunks(self, doc_ids: list[str]) -> list[Chunk]:
        rows = self._pg("SELECT * FROM chunks WHERE kind = 'summary' AND doc_id = ANY(%s) ORDER BY id",
                        (list(doc_ids),))
        return [self._chunk(r) for r in rows]

    def keyword_search(self, query: str, k: int = 20, doc_ids: list[str] | None = None) -> list[int]:
        """Full-text search. The query is reduced to plain words, so tsquery syntax in it can't do anything."""
        tokens = [t for t in re.findall(r"[a-z0-9]+", query.lower()) if t not in _STOPWORDS]
        if not tokens:
            return []
        rows = self._pg(
            "SELECT id FROM chunks, to_tsquery('simple', %s) q WHERE words @@ q "
            "AND (%s::text[] IS NULL OR doc_id = ANY(%s)) ORDER BY ts_rank_cd(words, q) DESC, id LIMIT %s",
            (" | ".join(tokens), doc_ids, doc_ids, k))
        return [r["id"] for r in rows]

    def vector_search(self, vector: list[float], k: int = 20, min_score: float = 0.2,
                      doc_ids: list[str] | None = None) -> list[int]:
        q = Vector(np.asarray(vector, dtype=np.float32))
        where, args = ("AND doc_id = ANY(%s)", [list(doc_ids)]) if doc_ids is not None else ("", [])
        rows = self._pg(f"SELECT id, 1 - (embedding <=> %s) AS score FROM chunks WHERE embedding IS NOT NULL {where} "
                        "ORDER BY embedding <=> %s LIMIT %s", (q, *args, q, k))
        return [r["id"] for r in rows if r["score"] >= min_score]

    def stats(self) -> dict[str, Any]:
        n = self._pg("SELECT count(*) AS chunks, count(embedding) AS embedded_chunks FROM chunks")[0]
        return {**super().stats(), **n}
