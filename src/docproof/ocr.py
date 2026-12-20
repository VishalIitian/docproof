"""Stage 0b: words with boxes for pages that have no text layer (scans and photos), from Tesseract.

Before OCR the page is cleaned up the way phone-scanner apps do it:
1. even out the lighting (divide by a blurred copy) and stretch the contrast, so shadows and dim corners don't
   swallow the text;
2. straighten it (find the tilt at which text rows line up best), since Tesseract gives up on tilted photos;
3. upscale to about 300 DPI.
Word boxes are then rotated back, so they line up with the original image the user sees.

Measured on the eval set by grounding the true values against the OCR words (how many can be found on the page):
phone photos went from 0 of 126 to 86 of 126, flatbed scans from 219 to 221 of 238. Values OCR still misses get low
confidence, which sends the invoice to review: the system says it couldn't check, rather than trusting the model.
"""

from __future__ import annotations

import math
import shutil

import numpy as np
from PIL import Image, ImageFilter, ImageOps

from .models import BBox, Page, Word

MIN_CONFIDENCE = 10  # Tesseract's 0-100 word confidence; grounding only keeps words that match a value anyway
MIN_WIDTH = 2400  # Tesseract reads best at roughly 300 DPI; an A4 page at 300 DPI is about 2480 px wide
MAX_SKEW = 4.0  # degrees; photos tilted more than this are rare, and searching wider finds false angles


class OcrUnavailable(RuntimeError):
    pass


def available() -> bool:
    return shutil.which("tesseract") is not None


def read_words(page: Page) -> list[Word]:
    if not available():
        raise OcrUnavailable("tesseract is not installed (brew install tesseract / apt install tesseract-ocr)")
    import pytesseract

    image = ImageOps.autocontrast(flatten_lighting(page.image.convert("L")), cutoff=1)
    angle = skew_angle(image)
    if angle:
        image = image.rotate(angle, fillcolor=255, resample=Image.BICUBIC)
    if image.width < MIN_WIDTH:
        image = image.resize((MIN_WIDTH, round(image.height * MIN_WIDTH / image.width)), Image.LANCZOS)
    data = pytesseract.image_to_data(image, output_type=pytesseract.Output.DICT, config="--psm 3")
    w, h = image.size
    words = []
    for text, conf, left, top, width, height in zip(data["text"], data["conf"], data["left"], data["top"],
                                                    data["width"], data["height"], strict=True):
        text = text.strip()
        if not text or float(conf) < MIN_CONFIDENCE:
            continue
        box = (left / w, top / h, (left + width) / w, (top + height) / h)
        row = (box[1] + box[3]) / 2  # on the straightened page, where lines are level
        if angle:
            box = rotate_box(box, -angle, w / h)  # back to the unrotated page
        words.append(Word(text=text, bbox=BBox(page=page.number, x0=box[0], y0=box[1], x1=box[2], y1=box[3]),
                          row=row))
    return words


def flatten_lighting(gray: Image.Image) -> Image.Image:
    """Divide each pixel by the local background brightness (a heavy blur): paper becomes white everywhere."""
    pixels = np.asarray(gray, dtype=np.float32)
    background = np.asarray(gray.filter(ImageFilter.GaussianBlur(radius=max(gray.size) // 40)), dtype=np.float32)
    return Image.fromarray(np.clip(pixels / np.maximum(background, 1) * 255, 0, 255).astype(np.uint8))


def skew_angle(gray: Image.Image, step: float = 0.25) -> float:
    """The rotation (degrees, counter-clockwise as PIL rotates) that makes text rows horizontal. When rows are level,
    the ink per pixel row alternates sharply between text and gaps; when tilted it smears. So pick the angle with
    the sharpest row profile."""
    ink = ImageOps.invert(gray.resize((gray.width // 2, gray.height // 2)))
    best, best_score = 0.0, -1.0
    for angle in np.arange(-MAX_SKEW, MAX_SKEW + step / 2, step):
        rows = np.asarray(ink.rotate(float(angle), fillcolor=0), dtype=np.float32).sum(axis=1)
        score = float(np.var(np.diff(rows)))
        if score > best_score:
            best, best_score = float(angle), score
    return best


def rotate_box(box: tuple[float, float, float, float], degrees: float, aspect: float) -> tuple[float, ...]:
    """Where a normalized box lands when the image (width / height = aspect) is rotated about its centre."""
    t = math.radians(degrees)
    xs, ys = [], []
    for x, y in [(box[0], box[1]), (box[2], box[1]), (box[0], box[3]), (box[2], box[3])]:
        dx, dy = (x - 0.5) * aspect, y - 0.5  # in units of image height, so the rotation isn't stretched
        xs.append((dx * math.cos(t) + dy * math.sin(t)) / aspect + 0.5)
        ys.append(-dx * math.sin(t) + dy * math.cos(t) + 0.5)
    return (max(0.0, min(xs)), max(0.0, min(ys)), min(1.0, max(xs)), min(1.0, max(ys)))
