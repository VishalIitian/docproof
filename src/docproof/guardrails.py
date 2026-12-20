"""Guardrails: checks around the model, so bad input, hostile documents and wrong answers are caught.

1. Input:   size, page and pixel limits; the file's bytes must match its extension.
2. Prompt injection: text on the page that tries to instruct the model is flagged. The model is also told the
            document is data, and its answer is schema-constrained, so an attack can at most change values; and a
            changed value won't be found on the page or won't add up, so it lands in review.
3. Output:  sanity checks on values (negative amounts, impossible dates).
4. Privacy: GSTINs, PANs, emails and phone numbers are masked in logs.
5. Review:  anything uncertain is routed to a human review queue instead of being trusted.
"""

from __future__ import annotations

import logging
import os
import re
from datetime import date
from pathlib import Path

from PIL import Image
from pydantic import BaseModel

from .models import BankStatement, ExtractionResult, Invoice, Page
from .textutil import page_text

MAX_FILE_BYTES = int(float(os.environ.get("DOCPROOF_MAX_FILE_MB", 20)) * 1024 * 1024)
MAX_PAGES = int(os.environ.get("DOCPROOF_MAX_PAGES", 10))
MAX_PIXELS = 60_000_000
Image.MAX_IMAGE_PIXELS = MAX_PIXELS  # Pillow refuses larger images (decompression bombs)

_MAGIC = {
    ".pdf": [b"%PDF-"],
    ".png": [b"\x89PNG\r\n\x1a\n"],
    ".jpg": [b"\xff\xd8\xff"],
    ".jpeg": [b"\xff\xd8\xff"],
    ".tif": [b"II*\x00", b"MM\x00*"],
    ".tiff": [b"II*\x00", b"MM\x00*"],
    ".webp": [b"RIFF"],
}


class InputRejected(ValueError):
    pass


# ---------------------------------------------------------------- 1. input


def check_file(path: str | Path) -> None:
    path = Path(path)
    size = path.stat().st_size
    if size > MAX_FILE_BYTES:
        raise InputRejected(f"{path.name} is {size / 1e6:.1f} MB; the limit is {MAX_FILE_BYTES / 1e6:.0f} MB")
    if size == 0:
        raise InputRejected(f"{path.name} is empty")
    suffix = path.suffix.lower()
    with path.open("rb") as f:
        head = f.read(16)
    if suffix in _MAGIC and not any(head.startswith(m) for m in _MAGIC[suffix]):
        raise InputRejected(f"{path.name} is not really a {suffix} file")


def check_pages(pages: list[Page]) -> None:
    if len(pages) > MAX_PAGES:
        raise InputRejected(f"{len(pages)} pages; the limit is {MAX_PAGES}")
    if not pages:
        raise InputRejected("the document has no pages")


# ---------------------------------------------------------------- 2. prompt injection

INJECTION_PATTERNS = [
    r"ignore (all |any |the )?(previous|prior|above|earlier) (instructions|prompts?|rules)",
    r"disregard (all |any |the )?(previous|prior|above|earlier|your)",
    r"(new|updated|override) instructions",
    r"system prompt",
    r"you are (now )?(an?|the) (ai|assistant|model|chatbot)",
    r"(note|message) to (the )?(ai|assistant|model|llm|chatgpt|claude)",
    r"\b(assistant|system)\s*:",
    r"(report|set|change|output) the (total|amount|value|gstin)\s+(as|to)\b",
    r"do not (extract|report|mention)",
]
_INJECTION = re.compile("|".join(f"(?:{p})" for p in INJECTION_PATTERNS), re.IGNORECASE)


def scan_for_injection(pages: list[Page]) -> list[str]:
    """Lines of the document that look like instructions aimed at an AI."""
    flags = []
    for page in pages:
        for line in page_text(page.words).splitlines():
            if _INJECTION.search(line):
                flags.append(f"page {page.number}: {line.strip()[:160]}")
    return flags


# ---------------------------------------------------------------- 3. output


def sanity_warnings(data: BaseModel | None) -> list[str]:
    """Values that can't be right whatever the page says: negative totals, impossible dates, a missing total."""
    warnings: list[str] = []
    if isinstance(data, Invoice):
        for name in ("subtotal", "cgst", "sgst", "igst", "total"):
            value = getattr(data, name)
            if value is not None and value < 0:
                warnings.append(f"{name} is negative ({value})")
        warnings += _date_warnings("invoice_date", data.invoice_date)
        if data.total is None:
            warnings.append("no total found")
    elif isinstance(data, BankStatement):
        warnings += _date_warnings("period_start", data.period_start) + _date_warnings("period_end", data.period_end)
        for i, t in enumerate(data.transactions):
            warnings += _date_warnings(f"transactions[{i}].date", t.date)
            if (t.debit or 0) < 0 or (t.credit or 0) < 0:
                warnings.append(f"transactions[{i}] has a negative debit or credit")
        if data.closing_balance is None:
            warnings.append("no closing balance found")
        if not data.transactions:
            warnings.append("no transactions found")
    return warnings


def _date_warnings(path: str, value: str | None) -> list[str]:
    if not value:
        return []
    try:
        d = date.fromisoformat(value)
    except ValueError:
        return [f"{path} {value!r} is not a YYYY-MM-DD date"]
    if not date(2000, 1, 1) <= d <= date.today().replace(year=date.today().year + 1):
        return [f"{path} {value} is implausible"]
    return []


# ---------------------------------------------------------------- 4. privacy

_PII = [
    (re.compile(r"\b(\d{2})[A-Z]{5}\d{4}[A-Z]([1-9A-Z]Z[0-9A-Z])\b"), r"\1**********\2"),  # GSTIN
    (re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b"), "[PAN]"),
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "[email]"),
    (re.compile(r"(?<!\d)(?:\+91[\s-]?)?[6-9]\d{9}(?!\d)"), "[phone]"),
    (re.compile(r"(?<!\d)\d{4}\s\d{4}\s\d{4}(?!\d)"), "[id]"),  # Aadhaar-style numbers
]


def mask_pii(text: str) -> str:
    for pattern, replacement in _PII:
        text = pattern.sub(replacement, text)
    return text


class PiiFilter(logging.Filter):
    """Attach to a logging handler to mask PII in every record it emits."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = mask_pii(record.getMessage())
        record.args = ()
        return True


def quiet_http_logs() -> None:
    """HTTP clients log every request at INFO (with URLs); keep our output to what we log ourselves."""
    for name in ("httpx", "httpx2", "httpcore", "openai", "anthropic"):
        logging.getLogger(name).setLevel(logging.WARNING)


def get_logger() -> logging.Logger:
    logger = logging.getLogger("docproof")
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.addFilter(PiiFilter())
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        logger.addHandler(handler)
        logger.setLevel(os.environ.get("DOCPROOF_LOG_LEVEL", "INFO"))
    return logger


# ---------------------------------------------------------------- 5. review


def review_reasons(result: ExtractionResult) -> list[str]:
    reasons = [f"possible duplicate of {d.document_id} ({d.reason}: invoice {d.invoice_number or '?'}, "
               f"{d.invoice_date or '?'}, total {d.total if d.total is not None else '?'})" for d in result.duplicates]
    reasons += [f"possible prompt injection: {flag}" for flag in result.injection_flags]
    reasons += [f"check failed: {c.name} ({c.detail})" for c in result.checks if not c.passed]
    # A key fact is the model's own summary, shown as "not proven" when its quote isn't on the page; answers are
    # checked on their own. So one unproven fact isn't a reason to review the document, but a page where most of
    # them can't be found (a poor scan, or the model reading something else) is.
    low = [path for path, tier in result.confidence.items() if tier == "low" and not path.startswith("key_facts[")]
    if low:
        reasons.append(f"low confidence: {', '.join(low[:8])}" + (" ..." if len(low) > 8 else ""))
    facts = [tier for path, tier in result.confidence.items() if path.startswith("key_facts[")]
    unproven = sum(tier == "low" for tier in facts)
    if len(facts) >= 3 and unproven > len(facts) / 2:
        reasons.append(f"{unproven} of {len(facts)} key facts couldn't be found on the page (a poor scan?)")
    reasons += result.warnings
    return reasons


def finalize_review(result: ExtractionResult) -> ExtractionResult:
    result.review_reasons = review_reasons(result)
    result.needs_review = bool(result.review_reasons)
    return result
