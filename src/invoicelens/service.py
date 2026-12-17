"""The full flow behind the API, CLI and MCP server: extract a document once, store it, and index it for RAG.

The same file uploaded twice is recognized by its SHA-256 and not sent to the model again.
"""

from __future__ import annotations

from pathlib import Path

from . import pipeline, rag
from .models import ExtractionResult
from .providers import LLM, get_llm
from .store import Store, file_sha256


def process(path: str | Path, store: Store, llm: LLM | None = None, filename: str | None = None) -> ExtractionResult:
    sha = file_sha256(path)
    existing = store.find_by_hash(sha)
    if existing:
        result = store.get(existing)
        assert result is not None
        return result
    llm = llm or get_llm()
    result, pages = pipeline.run(path, llm=llm)
    doc_id = store.save(result, pages, filename or Path(path).name, sha)
    result.document_id = doc_id
    result.warnings += rag.index_document(store, llm, doc_id, result, pages)
    return result
