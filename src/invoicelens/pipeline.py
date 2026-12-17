"""Runs the stages in order. Stages that aren't built yet are skipped with a warning, so each milestone works end
to end as soon as it's done."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from . import checks, grounding, ingest, llm, ocr
from .models import ExtractionResult


def extract(path: str | Path, model: str | None = None) -> ExtractionResult:
    warnings: list[str] = []
    pages = ingest.load(path)

    for page in pages:
        if not page.words:
            page.words = _optional(f"OCR (page {page.number})", lambda p=page: ocr.read_words(p), [], warnings)
            if page.words:
                page.words_source = "ocr"

    invoice, usage = llm.extract_invoice(pages, model=model)  # required: without it there is nothing to return

    citations = _optional("grounding", lambda: grounding.ground(invoice, pages), {}, warnings)
    results = _optional("checks", lambda: checks.run_all(invoice), [], warnings)
    confidence = _optional("confidence", lambda: checks.score_confidence(invoice, citations, results), {}, warnings)

    return ExtractionResult(invoice=invoice, citations=citations, checks=results, confidence=confidence,
                            usage=usage, warnings=warnings)


def _optional[T](stage: str, run: Callable[[], T], default: T, warnings: list[str]) -> T:
    try:
        return run()
    except NotImplementedError:
        warnings.append(f"{stage} skipped: not built yet")
        return default
