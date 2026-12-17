"""The spec for milestone 4. Delete the xfail marker below once checks.py is written."""

import pytest

from invoicelens.checks import run_all, score_confidence
from invoicelens.models import BBox, Citation, Invoice, LineItem

pytestmark = pytest.mark.xfail(raises=NotImplementedError, reason="milestone 4: checks not built yet")


def good_invoice(**changes):
    invoice = Invoice(
        line_items=[LineItem(description="Widget", quantity=2, unit_price=500.0, amount=1000.0),
                    LineItem(description="Gadget", quantity=1, unit_price=500.0, amount=500.0)],
        subtotal=1500.0, cgst=37.5, sgst=37.5, total=1575.0,
    )
    return invoice.model_copy(update=changes)


def by_name(results):
    return {r.name: r for r in results}


def test_a_consistent_invoice_passes_every_check():
    results = by_name(run_all(good_invoice()))
    assert {"line_items_sum", "tax_sum", "gst_split", "line_math"} <= results.keys()
    assert all(r.passed for r in results.values())


def test_a_wrong_total_fails_tax_sum():
    results = by_name(run_all(good_invoice(total=1675.0)))
    assert not results["tax_sum"].passed
    assert "total" in results["tax_sum"].fields
    assert results["line_items_sum"].passed


def test_rounding_within_tolerance_passes():
    assert by_name(run_all(good_invoice(total=1575.4)))["tax_sum"].passed


def test_igst_with_cgst_fails_gst_split():
    results = by_name(run_all(good_invoice(igst=75.0, total=1650.0)))
    assert not results["gst_split"].passed


def test_checks_are_skipped_when_a_field_is_missing():
    results = by_name(run_all(good_invoice(subtotal=None)))
    assert "line_items_sum" not in results


def test_confidence_tiers():
    invoice = good_invoice(total=1675.0, invoice_number="INV-2041")
    box = BBox(page=1, x0=0, y0=0, x1=0.1, y1=0.1)
    citations = {p: Citation(path=p, text="x", bbox=box) for p in ["subtotal", "cgst", "sgst", "total"]}
    tiers = score_confidence(invoice, citations, run_all(invoice))
    assert tiers["total"] == "low"  # found, but tax_sum failed
    assert tiers["invoice_number"] == "low"  # not found on the page
