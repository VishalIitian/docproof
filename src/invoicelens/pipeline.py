"""Runs the stages in order: guardrails on the input, ingest, OCR where needed, the model, grounding, checks,
confidence, and the review decision.

Only the model call is essential. If a later stage fails, the result still comes back, but with a warning and
marked for review: never silently.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from . import checks, grounding, guardrails, ingest, ocr
from .llm import extract_invoice
from .models import ExtractionResult, Page
from .providers import LLM, get_llm


def run(path: str | Path, llm: LLM | None = None, model: str | None = None) -> tuple[ExtractionResult, list[Page]]:
    log = guardrails.get_logger()
    guardrails.check_file(path)
    try:
        pages = ingest.load(path, max_pages=guardrails.MAX_PAGES)
    except ingest.TooManyPages as e:
        raise guardrails.InputRejected(str(e)) from e
    guardrails.check_pages(pages)
    warnings: list[str] = []

    for page in pages:
        if not page.words:
            try:
                page.words = ocr.read_words(page)
                page.words_source = "ocr" if page.words else "none"
            except ocr.OcrUnavailable as e:
                warnings.append(f"page {page.number} has no text layer and OCR is unavailable ({e}): no citations")

    injection = guardrails.scan_for_injection(pages)
    llm = llm or get_llm(model)
    invoice, usage = extract_invoice(pages, llm)

    citations = _stage("grounding", lambda: grounding.ground(invoice, pages), {}, warnings)
    results = _stage("checks", lambda: checks.run_all(invoice), [], warnings)
    confidence = _stage("confidence", lambda: checks.score_confidence(invoice, citations, results), {}, warnings)
    warnings += guardrails.sanity_warnings(invoice)

    result = ExtractionResult(invoice=invoice, citations=citations, checks=results, confidence=confidence,
                              injection_flags=injection, pages=len(pages), usage=usage, warnings=warnings)
    result.review_reasons = guardrails.review_reasons(result)
    result.needs_review = bool(result.review_reasons)
    log.info("extracted %s: invoice %s from %s, total %s, review=%s", Path(path).name, invoice.invoice_number,
             invoice.seller_name, invoice.total, result.needs_review)
    return result, pages


def extract(path: str | Path, model: str | None = None, llm: LLM | None = None) -> ExtractionResult:
    return run(path, llm=llm, model=model)[0]


def _stage[T](name: str, fn: Callable[[], T], default: T, warnings: list[str]) -> T:
    try:
        return fn()
    except Exception as e:  # a failed helper stage must not lose the extraction; it forces review instead
        warnings.append(f"{name} failed: {type(e).__name__}: {e}")
        return default
