"""Stage 0: turn a file into pages.

Each page gets an image (what the model reads) and, when the PDF has a text layer, the words on it with their boxes
(what grounding searches). Scans and photos come back with no words; ocr.py fills those in.
"""

from __future__ import annotations

import threading
from pathlib import Path

import pdfplumber
import pypdfium2 as pdfium
from PIL import Image, ImageOps

from .models import BBox, Page, Word

RENDER_DPI = 150  # an A4 page becomes about 1240 x 1754 px: sharp enough for small print, cheap enough to send
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff"}
SUPPORTED_SUFFIXES = IMAGE_SUFFIXES | {".pdf"}
# pdfium is not thread-safe: two threads inside it at once can crash the whole process (the web server and the
# eval runner both extract in threads), so every pdfium call goes through this lock.
_PDFIUM = threading.Lock()


class UnsupportedFile(ValueError):
    pass


class TooManyPages(ValueError):
    pass


def load(path: str | Path, max_pages: int | None = None) -> list[Page]:
    """max_pages is checked before anything is rendered, so a huge PDF is refused cheaply."""
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return _load_pdf(path, max_pages)
    if suffix in IMAGE_SUFFIXES:
        return [_load_image(path)]
    raise UnsupportedFile(f"{path.name}: expected a PDF or an image ({', '.join(sorted(SUPPORTED_SUFFIXES))})")


def _load_pdf(path: Path, max_pages: int | None) -> list[Page]:
    with _PDFIUM:
        pdf = pdfium.PdfDocument(path)
        try:
            if max_pages is not None and len(pdf) > max_pages:
                raise TooManyPages(f"{len(pdf)} pages; the limit is {max_pages}")
            images = [pdf[i].render(scale=RENDER_DPI / 72).to_pil().convert("RGB") for i in range(len(pdf))]
        finally:
            pdf.close()
    pages: list[Page] = []
    with pdfplumber.open(path) as plumber:
        for i, image in enumerate(images):
            words = _text_layer_words(plumber.pages[i], number=i + 1)
            pages.append(Page(number=i + 1, image=image, words=words, words_source="text_layer" if words else "none"))
    return pages


def _text_layer_words(page: pdfplumber.page.Page, number: int) -> list[Word]:
    w, h = float(page.width), float(page.height)
    return [
        Word(text=word["text"], bbox=BBox(page=number, x0=word["x0"] / w, y0=word["top"] / h,
                                          x1=word["x1"] / w, y1=word["bottom"] / h))
        for word in page.extract_words()
        if word["text"].strip()
    ]


def _load_image(path: Path) -> Page:
    with Image.open(path) as img:
        image = ImageOps.exif_transpose(img).convert("RGB")  # phone photos store their rotation in EXIF
    return Page(number=1, image=image)
