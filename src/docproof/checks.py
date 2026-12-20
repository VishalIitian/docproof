"""Stage 3: arithmetic and GST checks, then a confidence tier for every field.

Checks are plain code: "do the line items add up?" has an exact answer, and code never makes things up. A check
that lacks a field it needs is skipped, not failed.
"""

from __future__ import annotations

import re

from .models import CheckResult, Citation, Confidence, Invoice, flatten

TOLERANCE = 1.0  # rupees; printed totals are often rounded
UNGROUNDED_OK = {"currency"}  # inferred, not printed: found-on-page doesn't apply
_GSTIN = re.compile(r"\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]")
_GSTIN_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
_STATE_CODES = {f"{i:02d}" for i in range(1, 39)} | {"97", "99"}


def run_all(invoice: Invoice) -> list[CheckResult]:
    results: list[CheckResult] = []
    for check in (_line_items_sum, _tax_sum, _gst_split, _line_math, _gstins):
        results += check(invoice)
    return results


def _close(a: float, b: float) -> bool:
    return abs(a - b) <= TOLERANCE


def _line_items_sum(inv: Invoice) -> list[CheckResult]:
    if inv.subtotal is None or not inv.line_items:
        return []
    total = sum(item.amount for item in inv.line_items)
    fields = [f"line_items[{i}].amount" for i in range(len(inv.line_items))] + ["subtotal"]
    return [CheckResult(name="line_items_sum", passed=_close(total, inv.subtotal), fields=fields,
                        detail=f"line items add up to {total:.2f}; subtotal is {inv.subtotal:.2f}")]


def _taxes(inv: Invoice) -> dict[str, float]:
    return {name: value for name in ("cgst", "sgst", "igst") if (value := getattr(inv, name)) is not None}


def _tax_sum(inv: Invoice) -> list[CheckResult]:
    if inv.subtotal is None or inv.total is None:
        return []
    taxes = _taxes(inv)
    expected = inv.subtotal + sum(taxes.values())
    return [CheckResult(name="tax_sum", passed=_close(expected, inv.total), fields=["subtotal", *taxes, "total"],
                        detail=f"subtotal + tax is {expected:.2f}; total is {inv.total:.2f}")]


def _gst_split(inv: Invoice) -> list[CheckResult]:
    """Within one state, GST is charged as CGST + SGST in equal halves; across states, as IGST alone."""
    taxes = {k: v for k, v in _taxes(inv).items() if v}
    if not taxes:
        return []
    problems = []
    if "igst" in taxes and ({"cgst", "sgst"} & taxes.keys()):
        problems.append("IGST charged together with CGST/SGST")
    if {"cgst", "sgst"} <= taxes.keys() and not _close(taxes["cgst"], taxes["sgst"]):
        problems.append(f"CGST {taxes['cgst']:.2f} differs from SGST {taxes['sgst']:.2f}")
    if inv.seller_gstin and inv.buyer_gstin and len(inv.seller_gstin) >= 2 and len(inv.buyer_gstin) >= 2:
        same_state = inv.seller_gstin[:2] == inv.buyer_gstin[:2]
        if same_state and "igst" in taxes:
            problems.append("seller and buyer are in the same state, so IGST should not apply")
        if not same_state and ({"cgst", "sgst"} & taxes.keys()):
            problems.append("seller and buyer are in different states, so CGST/SGST should not apply")
    fields = list(taxes) + [p for p in ("seller_gstin", "buyer_gstin") if getattr(inv, p)]
    return [CheckResult(name="gst_split", passed=not problems, fields=fields, detail="; ".join(problems))]


def _line_math(inv: Invoice) -> list[CheckResult]:
    rows = [(i, item) for i, item in enumerate(inv.line_items)
            if item.quantity is not None and item.unit_price is not None]
    if not rows:
        return []
    wrong = [i for i, item in rows
             if abs(item.quantity * item.unit_price - item.amount) > max(TOLERANCE, 0.01 * abs(item.amount))]
    fields = [f"line_items[{i}].{f}" for i, _ in rows for f in ("quantity", "unit_price", "amount")]
    return [CheckResult(name="line_math", passed=not wrong, fields=fields,
                        detail=f"quantity x price differs from amount on rows {wrong}" if wrong else "")]


def gstin_check_char(first14: str) -> str:
    """The GSTIN check character: a base-36 checksum of the first 14 characters, weighted 1, 2, 1, 2, ..."""
    total = 0
    for i, ch in enumerate(first14.upper()):
        product = _GSTIN_CHARS.index(ch) * (2 if i % 2 else 1)
        total += product // 36 + product % 36
    return _GSTIN_CHARS[(36 - total % 36) % 36]


def gstin_valid(gstin: str) -> bool:
    """Format, state code, and check character."""
    g = gstin.strip().upper()
    return bool(_GSTIN.fullmatch(g)) and g[:2] in _STATE_CODES and gstin_check_char(g[:14]) == g[14]


def _gstins(inv: Invoice) -> list[CheckResult]:
    return [CheckResult(name="gstin_format", passed=gstin_valid(value), fields=[path],
                        detail="" if gstin_valid(value) else f"{path} is not a valid GSTIN")
            for path in ("seller_gstin", "buyer_gstin") if (value := getattr(inv, path))]


def score_confidence(invoice: Invoice, citations: dict[str, Citation], checks: list[CheckResult],
                     verified: set[str] | frozenset[str] = frozenset()) -> dict[str, Confidence]:
    """high: found on the page and every check covering it passed. medium: found, but no check covers it.
    low: not found on the page, or a check covering it failed. `verified` paths (a person corrected them) count as
    found even where OCR can't find them on the page."""
    tiers: dict[str, Confidence] = {}
    for path in flatten(invoice):
        covering = [c for c in checks if path in c.fields]
        found = path in citations or path in verified or path.rsplit(".", 1)[-1] in UNGROUNDED_OK
        if not found or any(not c.passed for c in covering):
            tiers[path] = "low"
        elif covering:
            tiers[path] = "high"
        else:
            tiers[path] = "medium"
    return tiers
