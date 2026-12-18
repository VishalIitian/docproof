"""Duplicate invoices: the same bill stored twice, so it could be paid twice.

The same file twice is caught earlier, by its SHA-256 (service.py). This catches the same invoice arriving as a
different file: a scan and later a phone photo, a forwarded copy, a re-sent PDF. Two rules, both for the same seller:

- the same invoice number, compared without spaces and punctuation ("INV/26-27/0386" = "INV-26-27-0386")
- the same date and total, whatever the number says (catches a misread or altered number)

The seller counts as the same if the GSTINs match or the names do once "Pvt Ltd" and the like are dropped (a phone
photo can misread one GSTIN character). Only earlier documents are compared, so the copy is flagged, not the
original. Rejected invoices don't count: uploading a rejected bill again is not a double payment.
"""

from __future__ import annotations

import re

from rapidfuzz import fuzz

from .models import Duplicate, Invoice
from .store import Store

NAME_MATCH = 90  # token_sort_ratio; tolerates an OCR typo, not a different company
_LEGAL = re.compile(r"\b(pvt|private|ltd|limited|llp|inc|co|company|corp|corporation|the)\b")


def norm_number(number: str | None) -> str:
    return re.sub(r"[^A-Z0-9]", "", (number or "").upper())


def norm_name(name: str | None) -> str:
    words = re.sub(r"[^a-z0-9 ]", " ", (name or "").lower())
    return " ".join(_LEGAL.sub(" ", words).split())


def same_seller(a: Invoice, row: dict) -> bool:
    if a.seller_gstin and row["seller_gstin"] and norm_number(a.seller_gstin) == norm_number(row["seller_gstin"]):
        return True
    x, y = norm_name(a.seller_name), norm_name(row["seller_name"])
    return bool(x and y) and fuzz.token_sort_ratio(x, y) >= NAME_MATCH


def find(store: Store, invoice: Invoice, exclude: str | None = None, before: float | None = None) -> list[Duplicate]:
    """Stored, non-rejected invoices (created before `before`, if given) that this invoice may repeat."""
    if not (invoice.seller_name or invoice.seller_gstin):
        return []
    number = norm_number(invoice.invoice_number)
    found = []
    for row in store.invoice_rows(before=before):
        if row["doc_id"] == exclude or not same_seller(invoice, row):
            continue
        if number and number == norm_number(row["invoice_number"]):
            reason = "same seller and invoice number"
        elif (invoice.invoice_date and invoice.invoice_date == row["invoice_date"] and invoice.total is not None
              and row["total"] is not None and abs(invoice.total - row["total"]) < 0.01):
            reason = "same seller, date and total"
        else:
            continue
        found.append(Duplicate(document_id=row["doc_id"], reason=reason, invoice_number=row["invoice_number"],
                               invoice_date=row["invoice_date"], total=row["total"]))
    return found
