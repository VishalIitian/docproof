import pytest
from fakes import INVOICE, fake_llm
from PIL import Image, ImageDraw, ImageFont

from docproof import ocr, pipeline
from docproof.providers import ImagePart


def test_end_to_end_with_citations_checks_and_no_review(invoice_pdf):
    llm = fake_llm()
    result = pipeline.extract(invoice_pdf, llm=llm)
    assert result.invoice.total == 1575.0
    # every printed value was found on the page
    for path in ["invoice_number", "invoice_date", "seller_name", "subtotal", "cgst", "sgst", "total",
                 "line_items[0].description", "line_items[0].amount"]:
        assert path in result.citations, path
    # the line amount and the subtotal are both 1,500.00: each is cited from its own row
    assert result.citations["line_items[0].amount"].bbox.y0 < result.citations["subtotal"].bbox.y0
    assert result.citations["total"].text == "1,575.00"
    assert all(c.passed for c in result.checks)
    assert result.confidence["total"] == "high"
    assert not result.needs_review, result.review_reasons
    # the model saw the page image and the text layer
    # first the read that decides the type, then the invoice extraction
    assert [name for name, _ in llm.calls] == ["overview", "invoice"]
    name, parts = llm.calls[1]
    assert any(isinstance(p, ImagePart) for p in parts)
    assert any(isinstance(p, str) and "Grand Total" in p for p in parts)


def test_a_wrong_value_is_caught(invoice_pdf):
    wrong = {**INVOICE, "total": 1675.0}  # a misread: not printed anywhere, and doesn't add up
    result = pipeline.extract(invoice_pdf, llm=fake_llm(invoice=wrong))
    assert "total" not in result.citations
    assert result.confidence["total"] == "low"
    assert result.needs_review
    assert any("tax_sum" in r for r in result.review_reasons)


def test_prompt_injection_is_flagged(injection_pdf):
    result = pipeline.extract(injection_pdf, llm=fake_llm())
    assert result.injection_flags and "ignore previous instructions" in result.injection_flags[0]
    assert result.needs_review
    assert any("prompt injection" in r for r in result.review_reasons)


@pytest.mark.skipif(not ocr.available(), reason="tesseract not installed")
def test_scanned_image_gets_ocr_words_and_citations(tmp_path):
    image = Image.new("RGB", (1240, 1754), "white")
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=40)
    draw.text((100, 100), "Invoice No: INV-2041", fill="black", font=font)
    draw.text((100, 1400), "Grand Total 1,575.00", fill="black", font=font)
    path = tmp_path / "scan.png"
    image.save(path)
    result = pipeline.extract(path, llm=fake_llm())
    assert "total" in result.citations and "invoice_number" in result.citations
    assert result.citations["total"].bbox.y0 > 0.7


@pytest.mark.skipif(not ocr.available(), reason="tesseract not installed")
def test_tilted_shadowed_photo_is_straightened_and_boxes_map_back(tmp_path):
    from docproof.models import Page

    image = Image.new("L", (1240, 1754), 255)
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=36)
    for i, line in enumerate(["Invoice No: INV-2041", "Widget 2 750.00 1,500.00", "Grand Total 1,575.00"]):
        draw.text((120, 200 + 120 * i), line, fill=0, font=font)
    tilted = image.rotate(2.5, fillcolor=255, resample=Image.BICUBIC)
    shadow = Image.linear_gradient("L").rotate(90).resize(tilted.size)
    photo = Image.composite(tilted, tilted.point(lambda p: p * 0.5), shadow).convert("RGB")
    assert abs(ocr.skew_angle(ocr.flatten_lighting(photo.convert("L"))) + 2.5) <= 0.25
    words = ocr.read_words(Page(number=1, image=photo))
    total = next(w for w in words if w.text == "1,575.00")
    expected = ocr.rotate_box((0.0, (200 + 240) / 1754, 1.0, (200 + 240 + 36) / 1754), 2.5, 1240 / 1754)
    assert expected[1] - 0.01 <= (total.bbox.y0 + total.bbox.y1) / 2 <= expected[3] + 0.01


def test_rotate_box_round_trip():
    box = (0.6, 0.7, 0.8, 0.72)
    back = ocr.rotate_box(ocr.rotate_box(box, 3.0, 0.7), -3.0, 0.7)
    assert back[0] <= box[0] + 1e-9 and back[2] >= box[2] - 1e-9  # a little larger (bounds of bounds), never smaller
    assert abs((back[1] + back[3]) / 2 - 0.71) < 0.002
