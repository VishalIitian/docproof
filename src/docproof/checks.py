"""Stage 3: arithmetic checks, then a confidence tier for every field.

Checks are plain code: "do the line items add up?" has an exact answer, and code never makes things up. A check
that lacks a field it needs is skipped, not failed.

- Invoices: line items add up to the subtotal, taxes to the total, CGST equals SGST, quantity x price per line,
  GSTIN check characters.
- Bank statements: opening balance + credits - debits = closing balance, every row's running balance follows from
  the row before, and dates run in order inside the statement period. A tampered or misread number breaks the
  chain at the row where it happened.
"""

from __future__ import annotations

import re
from datetime import date

from pydantic import BaseModel

from .models import BankStatement, CheckResult, Citation, Confidence, Invoice, flatten

TOLERANCE = 1.0  # rupees; printed totals are often rounded
UNGROUNDED_OK = {"currency"}  # inferred, not printed: found-on-page doesn't apply
_GSTIN = re.compile(r"\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]")
_GSTIN_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
_STATE_CODES = {f"{i:02d}" for i in range(1, 39)} | {"97", "99"}


def run_all(data: BaseModel | None) -> list[CheckResult]:
    results: list[CheckResult] = []
    if isinstance(data, Invoice):
        for check in (_line_items_sum, _tax_sum, _gst_split, _line_math, _gstins):
            results += check(data)
    elif isinstance(data, BankStatement):
        for check in (_balance_equation, _running_balance, _dates_in_order):
            results += check(data)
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


# ---------------------------------------------------------------- bank statements

STATEMENT_TOLERANCE = 0.01  # a bank's balances are exact to the paisa


def _balance_equation(st: BankStatement) -> list[CheckResult]:
    if st.opening_balance is None or st.closing_balance is None or not st.transactions:
        return []
    credits = sum(t.credit or 0 for t in st.transactions)
    debits = sum(t.debit or 0 for t in st.transactions)
    expected = round(st.opening_balance + credits - debits, 2)
    ok = abs(expected - st.closing_balance) <= STATEMENT_TOLERANCE
    paths = ["opening_balance", "closing_balance"] + [
        f"transactions[{i}].{f}" for i, t in enumerate(st.transactions) for f in ("debit", "credit")
        if getattr(t, f) is not None]
    return [CheckResult(name="balance_equation", passed=ok, fields=paths,
                        detail="" if ok else f"opening {st.opening_balance:,.2f} + credits {credits:,.2f} - debits "
                        f"{debits:,.2f} = {expected:,.2f}, but the closing balance is {st.closing_balance:,.2f}")]


def _running_balance(st: BankStatement) -> list[CheckResult]:
    """Each row's balance is the previous balance plus its credit minus its debit. The first row follows from the
    opening balance."""
    results = []
    previous = st.opening_balance
    for i, t in enumerate(st.transactions):
        if t.balance is None:
            previous = None
            continue
        if previous is not None:
            expected = round(previous + (t.credit or 0) - (t.debit or 0), 2)
            ok = abs(expected - t.balance) <= STATEMENT_TOLERANCE
            fields = [f"transactions[{i}].{f}" for f in ("balance", "debit", "credit") if getattr(t, f) is not None]
            if i > 0 and st.transactions[i - 1].balance is not None:
                fields.append(f"transactions[{i - 1}].balance")
            elif i == 0:
                fields.append("opening_balance")
            results.append(CheckResult(
                name="running_balance", passed=ok, fields=fields,
                detail="" if ok else f"row {i + 1} ({t.description[:40]}): {previous:,.2f} + {t.credit or 0:,.2f} - "
                f"{t.debit or 0:,.2f} = {expected:,.2f}, but the balance printed is {t.balance:,.2f}"))
        previous = t.balance
    failed = [r for r in results if not r.passed]
    # One result per row would flood the review queue; keep every failure but only one pass summarising the rest.
    if not failed and results:
        return [CheckResult(name="running_balance", passed=True,
                            fields=sorted({f for r in results for f in r.fields}), detail=f"{len(results)} rows")]
    return failed


def _iso(value: str | None) -> date | None:
    try:
        return date.fromisoformat(value) if value else None
    except ValueError:
        return None


def _dates_in_order(st: BankStatement) -> list[CheckResult]:
    dated = [(i, d) for i, t in enumerate(st.transactions) if (d := _iso(t.date))]
    if not dated:
        return []
    problems = [f"row {i + 1} ({d}) is before row {j + 1} ({e})"
                for (j, e), (i, d) in zip(dated, dated[1:], strict=False) if d < e]
    start, end = _iso(st.period_start), _iso(st.period_end)
    problems += [f"row {i + 1} ({d}) is outside the statement period" for i, d in dated
                 if (start and d < start) or (end and d > end)]
    return [CheckResult(name="dates_in_order", passed=not problems,
                        fields=[f"transactions[{i}].date" for i, _ in dated], detail="; ".join(problems[:5]))]


# ---------------------------------------------------------------- confidence


def score_confidence(data: BaseModel | None, citations: dict[str, Citation], checks: list[CheckResult],
                     verified: set[str] | frozenset[str] = frozenset()) -> dict[str, Confidence]:
    """high: found on the page and every check covering it passed. medium: found, but no check covers it.
    low: not found on the page, or a check covering it failed. `verified` paths (a person corrected them) count as
    found even where OCR can't find them on the page."""
    tiers: dict[str, Confidence] = {}
    for path in flatten(data):
        covering = [c for c in checks if path in c.fields]
        found = path in citations or path in verified or path.rsplit(".", 1)[-1] in UNGROUNDED_OK
        if not found or any(not c.passed for c in covering):
            tiers[path] = "low"
        elif covering:
            tiers[path] = "high"
        else:
            tiers[path] = "medium"
    return tiers
