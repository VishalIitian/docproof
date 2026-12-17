"""Stage 2: find each extracted value among the page's words, and return the box it came from."""

from __future__ import annotations

from .models import Citation, Invoice, Page


def ground(invoice: Invoice, pages: list[Page]) -> dict[str, Citation]:
    """TODO (milestone 2). The spec is tests/test_grounding.py.

    For every path in models.flatten(invoice):
      - Normalize the value and the page's words the same way. Numbers: drop commas, currency signs and spaces, so
        "₹1,575.00" matches 1575.0. Indian grouping ("1,00,000") must work too. Dates: several printed formats
        (01/03/2026, 1 Mar 2026) map to YYYY-MM-DD. Text: casefold and collapse spaces.
      - Values that span several words (names, descriptions): slide a window over consecutive words and score it
        with rapidfuzz.fuzz.ratio.
      - Take the best match above a threshold, and join its word boxes with BBox.union.
      - If a value appears more than once (a total printed twice), prefer the one next to its label
        ("Total", "Grand Total").
    A value that isn't found gets no citation. That's not an error: checks.score_confidence uses it.
    """
    raise NotImplementedError("Grounding is milestone 2 in docs/ROADMAP.md")
