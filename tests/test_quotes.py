from conftest import AGREEMENT_LINES, make_pdf

from docproof import ingest
from docproof.quotes import QuoteFinder, differing_numbers, status, unsupported_numbers, value_in_quote


def _pages(tmp_path):
    path = tmp_path / "a.pdf"
    path.write_bytes(make_pdf(AGREEMENT_LINES))
    return ingest.load(path)


def test_a_quote_across_two_lines_gets_a_box_per_line(tmp_path):
    finder = QuoteFinder(_pages(tmp_path))
    match = finder.find("The monthly rent is Rs. 25,000 payable on or before the 5th of every month.", 1)
    assert match is not None and status(match.score) == "verified"
    assert len(match.boxes) == 2
    assert match.boxes[0].y0 < match.boxes[1].y0  # top line first
    assert match.text.startswith("The monthly rent") and match.text.endswith("month.")


def test_punctuation_case_and_spacing_dont_matter(tmp_path):
    match = QuoteFinder(_pages(tmp_path)).find("THE TENANT SHALL PAY A SECURITY DEPOSIT OF RS 1,50,000")
    assert match is not None and status(match.score) == "verified"


def test_an_invented_quote_is_not_found(tmp_path):
    finder = QuoteFinder(_pages(tmp_path))
    assert finder.find("No pets are allowed in the flat.") is None
    assert finder.find("ab") is None  # too short to prove anything


def test_a_paraphrase_is_at_best_weak(tmp_path):
    match = QuoteFinder(_pages(tmp_path)).find("Either party can terminate this agreement by giving two months notice")
    assert match is None or status(match.score) != "verified"


def test_numbers_in_a_claim_must_be_in_its_quote():
    quote = "1. The monthly rent is Rs. 25,000 payable on or before the 5th of every month."
    assert unsupported_numbers("The rent is Rs. 25,000 a month.", [quote]) == []
    assert unsupported_numbers("The rent is Rs. 26,000 a month.", [quote]) == ["26,000"]
    assert unsupported_numbers("Rent is due by the 5th.", [quote]) == []
    # figures computed by code count as support
    assert unsupported_numbers("In all, INR 50,000.00 was paid.", [], computed={"sum_total": 50000.0}) == []
    # number words and dates in the quote support digits in the claim
    assert unsupported_numbers("Notice is 2 months.", ["with two months notice"]) == []
    assert unsupported_numbers("It starts in 2026.", ["from 01/04/2026"]) == []


def test_value_in_quote():
    quote = "The tenant shall pay a security deposit of Rs. 1,50,000, refundable at the end of the term."
    assert value_in_quote("Rs. 1,50,000", quote)
    assert value_in_quote(150000, quote)
    assert not value_in_quote("Rs. 1,25,000", quote)
    assert not value_in_quote("Rs. 50,000", quote)  # 50,000 is not 1,50,000
    assert value_in_quote("11 months", "The term is eleven months from 1 April 2026.")
    assert value_in_quote("2026-04-01", "from 1 April 2026")
    assert not value_in_quote("three months", "with two months notice")
    assert value_in_quote("refundable", quote)


def test_numbers_a_close_quote_gets_different_from_the_page():
    assert differing_numbers("founded in 1944 by J. Pascrell", "founded in 1044 by J. Paserell") == (["1944"], ["1044"])
    assert differing_numbers("rent of Rs.25,000/-", "rent of Rs. 25,000") == ([], [])  # same number, other format
    assert differing_numbers("due on 01/03/2026", "due on 1/3/2026") == ([], [])
    assert differing_numbers("a deposit of Rs. 1,50,000", "a deposit of Rs.") == (["1,50,000"], [])
