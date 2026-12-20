"""Runs the stages in order: guardrails on the input, ingest, OCR where needed, the model, grounding, checks,
confidence, and the review decision.

The model is called once or twice. The first read says what the document is (unless the caller already knows) and,
for documents without a schema, gives key facts with quotes. Invoices and bank statements then get their own
extraction. Code checks everything the model said: typed values are found on the page (grounding.py), quotes are
found on the page (quotes.py), and arithmetic is redone (checks.py).

Only the model calls are essential. If a later stage fails, the result still comes back, but with a warning and
marked for review: never silently.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from . import checks, grounding, guardrails, ingest, ocr, quotes
from .llm import extract_invoice, extract_statement, read_overview
from .models import BankStatement, DocType, ExtractionResult, Invoice, Overview, Page, Usage
from .providers import LLM, get_llm


def run(path: str | Path, llm: LLM | None = None, model: str | None = None,
        doc_type: DocType | None = None) -> tuple[ExtractionResult, list[Page]]:
    """doc_type: "invoice", "bank_statement" or "other" when known; None to let the model decide."""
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
    usage = Usage()
    overview: Overview | None = None
    if doc_type is None or doc_type == "other":
        overview, usage = read_overview(pages, llm)
        doc_type = doc_type or overview.doc_type

    invoice: Invoice | None = None
    statement: BankStatement | None = None
    if doc_type == "invoice":
        invoice, more = extract_invoice(pages, llm)
        usage = usage + more
    elif doc_type == "bank_statement":
        statement, more = extract_statement(pages, llm)
        usage = usage + more
    data = invoice or statement
    facts = overview.key_facts if overview is not None and doc_type == "other" else []

    citations = _stage("grounding", lambda: grounding.ground(data, pages), {}, warnings)
    results = _stage("checks", lambda: checks.run_all(data), [], warnings)
    confidence = _stage("confidence", lambda: checks.score_confidence(data, citations, results), {}, warnings)
    fact_citations, fact_confidence = _stage("key facts", lambda: quotes.verify_facts(facts, pages), ({}, {}),
                                             warnings)
    warnings += guardrails.sanity_warnings(data)

    result = ExtractionResult(
        doc_type=doc_type, title=overview.title if overview else default_title(data),
        summary=overview.summary if overview else None, key_facts=facts, invoice=invoice, statement=statement,
        citations=citations | fact_citations, checks=results, confidence=confidence | fact_confidence,
        injection_flags=injection, pages=len(pages), usage=usage, warnings=warnings)
    guardrails.finalize_review(result)
    log.info("read %s: %s (%s), %d pages, review=%s", Path(path).name, result.title, doc_type, len(pages),
             result.needs_review)
    return result, pages


def default_title(data: Invoice | BankStatement | None) -> str | None:
    """A title from the typed fields, for when the first read was skipped."""
    if isinstance(data, Invoice):
        return f"Invoice {data.invoice_number or '(no number)'} from {data.seller_name or 'unknown seller'}"
    if isinstance(data, BankStatement):
        period = f", {data.period_start} to {data.period_end}" if data.period_start or data.period_end else ""
        return f"{data.bank_name or 'Bank'} statement{period}"
    return None


def extract(path: str | Path, model: str | None = None, llm: LLM | None = None,
            doc_type: DocType | None = None) -> ExtractionResult:
    return run(path, llm=llm, model=model, doc_type=doc_type)[0]


def _stage[T](name: str, fn: Callable[[], T], default: T, warnings: list[str]) -> T:
    try:
        return fn()
    except Exception as e:  # a failed helper stage must not lose the extraction; it forces review instead
        warnings.append(f"{name} failed: {type(e).__name__}: {e}")
        return default
