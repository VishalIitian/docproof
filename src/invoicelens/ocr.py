"""Stage 0b: words with boxes for pages that have no text layer (scans and photos)."""

from __future__ import annotations

from .models import Page, Word


def read_words(page: Page) -> list[Word]:
    """TODO (milestone 3).

    pytesseract.image_to_data(page.image, output_type=pytesseract.Output.DICT) gives text, left, top, width, height
    and conf for every word. Divide by page.image.size to normalize the boxes, and drop empty words and words with
    conf < 0. Needs the tesseract program (brew install tesseract) and `uv add pytesseract`.
    """
    raise NotImplementedError("OCR is milestone 3 in docs/ROADMAP.md")
