"""Stage 3: arithmetic and GST checks, then a confidence tier for every field.

Checks are plain code: "do the line items add up?" has an exact answer, and code never makes things up.
"""

from __future__ import annotations

from .models import CheckResult, Citation, Confidence, Invoice

TOLERANCE = 1.0  # rupees; printed totals are often rounded


def run_all(invoice: Invoice) -> list[CheckResult]:
    """TODO (milestone 4). The spec is tests/test_checks.py. One CheckResult per check:

      - line_items_sum: sum of line_items[*].amount is subtotal, within TOLERANCE
      - tax_sum: subtotal + cgst + sgst + igst is total, within TOLERANCE
      - gst_split: an intra-state invoice charges CGST == SGST and no IGST; an inter-state one only IGST
      - line_math: quantity x unit_price is amount, for every row that has all three
      - gstin_format: 15 characters, a state code 01-38, a PAN in characters 3-12, and a valid check character
        (look up how the GSTIN checksum is computed)

    Skip a check (return nothing for it) when a field it needs is null; don't fail it.
    """
    raise NotImplementedError("Checks are milestone 4 in docs/ROADMAP.md")


def score_confidence(invoice: Invoice, citations: dict[str, Citation],
                     checks: list[CheckResult]) -> dict[str, Confidence]:
    """TODO (milestone 4). One tier per path in models.flatten(invoice):

      - high: found on the page, and every check covering it passed
      - medium: found on the page, but no check covers it
      - low: not found on the page, or a check covering it failed
    """
    raise NotImplementedError("Confidence is milestone 4 in docs/ROADMAP.md")
