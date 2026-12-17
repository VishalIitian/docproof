import pytest

from invoicelens.models import BBox, Word
from invoicelens.textutil import compact, date_candidates, page_lines, parse_number


@pytest.mark.parametrize("text, value", [
    ("1,575.00", 1575.0), ("₹1,575.00", 1575.0), ("Rs.1,00,000.00", 100000.0), ("Rs. 250", 250.0),
    ("INR 99.5", 99.5), ("1,575/-", 1575.0), ("(250.00)", -250.0), ("37.50:", 37.5), ("2", 2.0),
])
def test_parse_number(text, value):
    assert parse_number(text) == value


@pytest.mark.parametrize("text", ["INV-2041", "01/03/2026", "18%", "GSTIN", ""])
def test_parse_number_rejects_non_numbers(text):
    assert parse_number(text) is None


@pytest.mark.parametrize("text, iso", [
    ("01/03/2026", "2026-03-01"), ("01-03-26", "2026-03-01"), ("1 Mar 2026", "2026-03-01"),
    ("01-Mar-2026", "2026-03-01"), ("March 1, 2026", "2026-03-01"), ("1st March 2026", "2026-03-01"),
    ("2026-03-01", "2026-03-01"), ("01.03.2026", "2026-03-01"),
])
def test_date_candidates(text, iso):
    assert iso in date_candidates(text)


def test_ambiguous_dates_give_both_readings():
    assert date_candidates("03/04/2026") == {"2026-04-03", "2026-03-04"}
    assert date_candidates("31/12/2026") == {"2026-12-31"}


def test_compact():
    assert compact("GSTIN: 29 ABCDE") == "gstin29abcde"


def test_page_lines_groups_by_row_and_orders_left_to_right():
    def w(text, x0, y0):
        return Word(text=text, bbox=BBox(page=1, x0=x0, y0=y0, x1=x0 + 0.1, y1=y0 + 0.02))

    lines = page_lines([w("Total", 0.5, 0.80), w("Invoice", 0.1, 0.10), w("1,575.00", 0.7, 0.805), w("No", 0.3, 0.1)])
    assert [line.text for line in lines] == ["Invoice No", "Total 1,575.00"]
