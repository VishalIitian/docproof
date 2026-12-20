"""Stage 2: find each extracted value among the page's words, and return the box it came from.

Numbers and dates are compared by meaning ("₹1,575.00" is 1575.0; "01/03/2026" is 2026-03-01), text by fuzzy
match. When a value is printed more than once, context decides: a value in a table row (an invoice line item, a
statement transaction) must sit on the row of its description, and a total should sit next to its label ("Grand
Total", not "Sub total"). It works on any typed data, invoices and bank statements alike. A value that can't be
found gets no citation; checks.score_confidence treats that as a warning sign.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel
from rapidfuzz import fuzz

from .models import BBox, Citation, Page, Word, flatten
from .textutil import compact, date_candidates, norm_text, parse_number, same_row

LABELS = {
    "invoice_number": ["invoice no", "invoice number", "invoice #", "inv no", "bill no", "invoice"],
    "invoice_date": ["invoice date", "date", "dated"],
    "seller_gstin": ["gstin", "gst no", "gst"],
    "buyer_gstin": ["gstin", "gst no", "gst"],
    "subtotal": ["sub total", "subtotal", "taxable value", "taxable amount", "total before tax"],
    "cgst": ["cgst"],
    "sgst": ["sgst", "utgst"],
    "igst": ["igst"],
    "total": ["grand total", "total amount", "amount payable", "total payable", "net amount", "balance due", "total"],
    "opening_balance": ["opening balance", "balance b/f", "brought forward", "opening bal"],
    "closing_balance": ["closing balance", "balance c/f", "carried forward", "closing bal"],
    "period_start": ["from", "period", "statement period"],
    "period_end": ["to", "period", "statement period"],
    "account_number": ["account no", "account number", "a/c no", "a/c"],
}
NOT_LABELS = {"total": ["sub total", "subtotal", "taxable", "total tax"], "invoice_date": ["due date", "due"]}
UNGROUNDED = {"currency"}  # inferred from symbols such as ₹, so often not printed as such
TEXT_THRESHOLD = 85


@dataclass
class _Candidate:
    page: int  # index into pages
    start: int  # first word index
    words: list[Word]
    base: float  # how well the text matches the value, 0-100

    @property
    def bbox(self) -> BBox:
        box = self.words[0].bbox
        for w in self.words[1:]:
            box = box.union(w.bbox)
        return box

    @property
    def keys(self) -> set[tuple[int, int]]:
        return {(self.page, self.start + i) for i in range(len(self.words))}


def ground(data: BaseModel | None, pages: list[Page]) -> dict[str, Citation]:
    values = flatten(data)
    citations: dict[str, Citation] = {}
    claimed: set[tuple[int, int]] = set()
    rows: dict[tuple[str, int], BBox] = {}  # (table, row index) -> the box of the row's description

    for path in sorted(values, key=_priority):
        if _field(path) in UNGROUNDED:
            continue
        candidates = _candidates(path, values[path], pages)
        if not candidates:
            continue
        best = max(candidates, key=lambda c: _score(c, path, pages, claimed, rows))
        claimed |= best.keys
        citations[path] = Citation(path=path, text=" ".join(w.text for w in best.words), bbox=best.bbox)
        row = _row(path)
        if row is not None and _field(path) == "description":
            rows[row] = best.bbox
    return citations


# ---------------------------------------------------------------- candidates


def _candidates(path: str, value: Any, pages: list[Page]) -> list[_Candidate]:
    out: list[_Candidate] = []
    if isinstance(value, bool):
        return out
    if isinstance(value, int | float):
        for p, page in enumerate(pages):
            for i, word in enumerate(page.words):
                number = parse_number(word.text)
                if number is not None and abs(number - value) < 0.005:
                    out.append(_Candidate(p, i, [word], 100.0))
        return out

    text = str(value)
    is_date = _is_date_field(path) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", text) is not None
    is_code = " " not in text.strip() and any(ch.isdigit() for ch in text)
    n = len(text.split())
    sizes = range(1, 5) if is_date else range(max(1, n - 1), n + 3)
    for p, page in enumerate(pages):
        for i in range(len(page.words)):
            best: _Candidate | None = None
            for size in sizes:
                window = page.words[i:i + size]
                if len(window) < size:
                    break
                joined = " ".join(w.text for w in window)
                if is_date:
                    score = 100.0 if text in date_candidates(joined) else 0.0
                elif is_code:
                    score = 100.0 if compact(joined) == compact(text) else fuzz.ratio(compact(joined), compact(text))
                else:
                    score = fuzz.ratio(norm_text(joined), norm_text(text))
                if score >= TEXT_THRESHOLD and (best is None or score > best.base):
                    best = _Candidate(p, i, window, score)
            if best:
                out.append(best)
    return out


# ---------------------------------------------------------------- choosing between candidates


def _score(c: _Candidate, path: str, pages: list[Page], claimed: set, rows: dict[tuple[str, int], BBox]) -> float:
    score = c.base
    if c.keys & claimed:
        score -= 60  # already the source of another value
    item = _row(path)
    field = _field(path)
    if item is not None and field != "description" and item in rows:
        score += 50 if same_row(c.bbox, rows[item]) else -30
    labels = LABELS.get(field)
    if labels and item is None:
        context = compact(_context(c, pages[c.page].words))
        if any(compact(label) in context for label in labels):
            score += 30
        if any(compact(label) in context for label in NOT_LABELS.get(field, [])):
            score -= 40
    if field == "total":
        score += 5 * c.bbox.y0  # grand totals sit low on the page
    if item is not None and field in ("amount", "balance"):
        # when quantity is 1, price and amount print the same number: amount is the right one (and a statement's
        # running balance is its rightmost column)
        score += 2 * c.bbox.x0
    if item is not None and field == "unit_price":
        score -= 2 * c.bbox.x0
    return score - 0.1 * len(c.words)  # prefer the tightest match


def _context(c: _Candidate, words: list[Word]) -> str:
    """The words to the left on the same line, else the words just above: where a label sits."""
    box = c.bbox
    left = sorted((w for w in words if same_row(w.bbox, box) and w.bbox.x1 <= box.x0 + 0.01),
                  key=lambda w: w.bbox.x0)[-6:]
    if left:
        return " ".join(w.text for w in left)
    above = [w for w in words if w.bbox.page == box.page and 0 <= box.y0 - w.bbox.y1 < 0.03
             and w.bbox.x0 < box.x1 and w.bbox.x1 > box.x0]
    return " ".join(w.text for w in sorted(above, key=lambda w: w.bbox.x0))


# ---------------------------------------------------------------- paths


def _field(path: str) -> str:
    return path.rsplit(".", 1)[-1]


def _row(path: str) -> tuple[str, int] | None:
    """("line_items", 2) for "line_items[2].amount"; None for a value outside a table."""
    m = re.match(r"(\w+)\[(\d+)\]", path)
    return (m.group(1), int(m.group(2))) if m else None


def _is_date_field(path: str) -> bool:
    field = _field(path)
    return field == "date" or field.endswith("_date") or field.startswith("period_")


def _priority(path: str) -> tuple[int, str]:
    """Descriptions first (they anchor their rows), then the rest of each row, then headers, then totals."""
    field = _field(path)
    if field == "description":
        rank = 0
    elif "[" in path:
        rank = 1
    elif field in ("subtotal", "cgst", "sgst", "igst", "total", "opening_balance", "closing_balance"):
        rank = 3
    else:
        rank = 2
    return rank, path
