import pytest

from invoicelens.models import BBox, Invoice, LineItem, flatten


def test_flatten_gives_paths_for_non_null_values():
    invoice = Invoice(invoice_number="INV-2041", total=1575.0,
                      line_items=[LineItem(description="Widget", amount=500.0),
                                  LineItem(description="Gadget", quantity=2, amount=1000.0)])
    assert flatten(invoice) == {
        "invoice_number": "INV-2041",
        "line_items[0].description": "Widget",
        "line_items[0].amount": 500.0,
        "line_items[1].description": "Gadget",
        "line_items[1].quantity": 2.0,
        "line_items[1].amount": 1000.0,
        "total": 1575.0,
    }


def test_bbox_union():
    a = BBox(page=1, x0=0.1, y0=0.2, x1=0.3, y1=0.25)
    b = BBox(page=1, x0=0.35, y0=0.19, x1=0.5, y1=0.24)
    assert a.union(b) == BBox(page=1, x0=0.1, y0=0.19, x1=0.5, y1=0.25)
    with pytest.raises(ValueError):
        a.union(BBox(page=2, x0=0, y0=0, x1=1, y1=1))
