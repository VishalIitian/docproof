"""Grounding: each value is found on the page, using context when it is printed more than once."""

import pytest
from PIL import Image

from invoicelens.grounding import ground
from invoicelens.models import BBox, Invoice, LineItem, Page, Word


def word(text, x0, y0, x1, y1):
    return Word(text=text, bbox=BBox(page=1, x0=x0, y0=y0, x1=x1, y1=y1))


@pytest.fixture
def page():
    words = [
        word("Tax", 0.05, 0.05, 0.10, 0.07), word("Invoice", 0.11, 0.05, 0.20, 0.07),
        word("No:", 0.05, 0.10, 0.09, 0.12), word("INV-2041", 0.10, 0.10, 0.20, 0.12),
        word("Date:", 0.60, 0.10, 0.66, 0.12), word("01/03/2026", 0.67, 0.10, 0.80, 0.12),
        word("Acme", 0.05, 0.15, 0.11, 0.17), word("Traders", 0.12, 0.15, 0.22, 0.17),
        word("Widget", 0.05, 0.40, 0.14, 0.42), word("1,500.00", 0.80, 0.40, 0.92, 0.42),
        word("Sub", 0.60, 0.60, 0.65, 0.62), word("total", 0.66, 0.60, 0.72, 0.62),
        word("1,500.00", 0.80, 0.60, 0.92, 0.62),
        word("Grand", 0.60, 0.70, 0.67, 0.72), word("Total", 0.68, 0.70, 0.74, 0.72),
        word("₹1,575.00", 0.80, 0.70, 0.92, 0.72),
    ]
    return Page(number=1, image=Image.new("RGB", (10, 10)), words=words, words_source="text_layer")


def test_numbers_match_their_printed_form(page):
    citations = ground(Invoice(total=1575.0), [page])
    assert citations["total"].bbox == BBox(page=1, x0=0.80, y0=0.70, x1=0.92, y1=0.72)
    assert citations["total"].path == "total"


def test_dates_match_other_printed_formats(page):
    citations = ground(Invoice(invoice_date="2026-03-01"), [page])
    assert citations["invoice_date"].text == "01/03/2026"


def test_multi_word_values_join_their_boxes(page):
    citations = ground(Invoice(seller_name="Acme Traders"), [page])
    assert citations["seller_name"].bbox == BBox(page=1, x0=0.05, y0=0.15, x1=0.22, y1=0.17)


def test_repeated_values_prefer_the_one_next_to_their_label(page):
    invoice = Invoice(subtotal=1500.0, line_items=[LineItem(description="Widget", amount=1500.0)])
    citations = ground(invoice, [page])
    assert citations["subtotal"].bbox.y0 == 0.60  # next to "Sub total", not the line item row
    assert citations["line_items[0].amount"].bbox.y0 == 0.40


def test_values_not_on_the_page_get_no_citation(page):
    citations = ground(Invoice(invoice_number="INV-9999", total=1575.0), [page])
    assert "invoice_number" not in citations
    assert "total" in citations


def test_quantity_one_rows_cite_the_amount_column(tmp_path):
    from conftest import make_pdf

    from invoicelens import ingest
    from invoicelens.models import Invoice, LineItem

    path = tmp_path / "q1.pdf"
    path.write_bytes(make_pdf([(72, 600, "Laptop repair"), (250, 600, "1"), (320, 600, "2,145.00"),
                               (450, 600, "2,145.00")]))
    invoice = Invoice(line_items=[LineItem(description="Laptop repair", quantity=1, unit_price=2145.0, amount=2145.0)])
    citations = ground(invoice, ingest.load(path))
    assert citations["line_items[0].amount"].bbox.x0 > 0.7
    assert citations["line_items[0].unit_price"].bbox.x0 < 0.6
