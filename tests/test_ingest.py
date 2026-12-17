import pytest

from invoicelens import ingest


def test_pdf_text_layer_words_and_image(text_pdf):
    pages = ingest.load(text_pdf)
    assert len(pages) == 1
    page = pages[0]
    assert page.words_source == "text_layer"
    assert [w.text for w in page.words] == ["INVOICE", "INV-2041", "Total", "1,575.00"]
    # 612 x 792 pt rendered at 150 DPI (the renderer may round up by a pixel)
    width, height = page.image.size
    assert width == pytest.approx(612 * 150 / 72, abs=1)
    assert height == pytest.approx(792 * 150 / 72, abs=1)


def test_boxes_are_normalized_from_the_top_left(text_pdf):
    words = {w.text: w.bbox for w in ingest.load(text_pdf)[0].words}
    title, total = words["INVOICE"], words["Total"]
    for box in words.values():
        assert 0 <= box.x0 < box.x1 <= 1 and 0 <= box.y0 < box.y1 <= 1
        assert box.page == 1
    assert title.y0 < 0.1  # printed near the top
    assert 0.8 < total.y0 < 0.9  # printed near the bottom
    assert title.x0 == pytest.approx(72 / 612, abs=0.01)


def test_image_has_no_words(photo):
    pages = ingest.load(photo)
    assert len(pages) == 1
    assert pages[0].words == [] and pages[0].words_source == "none"
    assert pages[0].image.size == (800, 1000)


def test_unsupported_file(tmp_path):
    path = tmp_path / "invoice.docx"
    path.write_bytes(b"not really a docx")
    with pytest.raises(ingest.UnsupportedFile):
        ingest.load(path)
