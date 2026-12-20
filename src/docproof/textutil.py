"""Text helpers shared by grounding, guardrails and RAG.

They read lines off a page, and normalize numbers, dates and text, so a value the model wrote can be compared
with the words printed on the page ("Rs. 1,00,000.00" is 100000.0; "01/03/2026" is 2026-03-01).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

from .models import BBox, Word

# ---------------------------------------------------------------- numbers

_LEADING_CURRENCY = re.compile(r"^(?:rs\.?|inr|₹|\$|usd)\s*", re.IGNORECASE)
_TRAILING_CURRENCY = re.compile(r"\s*(?:rs\.?|inr|₹)$", re.IGNORECASE)
_NUMBER = re.compile(r"-?\d+(?:\.\d+)?")


def parse_number(text: str) -> float | None:
    """The number a printed token stands for, or None. Handles "₹1,575.00", "Rs.1,00,000", "1,575/-", "(250.00)"."""
    s = text.strip().rstrip(":;")
    if s.endswith("/-"):
        s = s[:-2]
    negative = s.startswith("(") and s.endswith(")")
    s = s.strip("()")
    s = _TRAILING_CURRENCY.sub("", _LEADING_CURRENCY.sub("", s))
    s = s.replace(",", "").replace(" ", "")
    if s.endswith("."):
        s = s[:-1]
    if not _NUMBER.fullmatch(s):
        return None
    value = float(s)
    return -value if negative else value


# ---------------------------------------------------------------- dates

_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}


def _iso(year: int, month: int, day: int) -> str | None:
    if year < 100:
        year += 2000
    try:
        return date(year, month, day).isoformat()
    except ValueError:
        return None


def date_candidates(text: str) -> set[str]:
    """Every ISO date a printed date could mean. "01/03/2026" gives both 2026-03-01 (day first, the Indian way) and
    2026-01-03 (month first); "1 Mar 2026", "01-Mar-26" and "March 1, 2026" give 2026-03-01."""
    t = text.strip().lower().replace(",", " ").strip(".:")
    found: set[str | None] = set()
    m = re.fullmatch(r"(\d{1,4})[/\-.](\d{1,2})[/\-.](\d{1,4})", t)
    if m:
        a, b, c = (int(x) for x in m.groups())
        if len(m.group(1)) == 4:
            found.add(_iso(a, b, c))
        elif len(m.group(3)) in (2, 4):
            found.update({_iso(c, b, a), _iso(c, a, b)})
    parts = re.sub(r"(\d)(st|nd|rd|th)\b", r"\1", re.sub(r"[\-/.]", " ", t)).split()
    if len(parts) == 3 and parts[2].isdigit():
        if parts[0].isdigit() and parts[1][:3] in _MONTHS:
            found.add(_iso(int(parts[2]), _MONTHS[parts[1][:3]], int(parts[0])))
        elif parts[1].isdigit() and parts[0][:3] in _MONTHS:
            found.add(_iso(int(parts[2]), _MONTHS[parts[0][:3]], int(parts[1])))
    found.discard(None)
    return found  # type: ignore[return-value]


# ---------------------------------------------------------------- text


def norm_text(text: str) -> str:
    """Casefolded, single-spaced, without punctuation at the ends."""
    return re.sub(r"\s+", " ", text.casefold()).strip(" .,:;-")


def compact(text: str) -> str:
    """Letters and digits only: "GSTIN: 29 ABCDE" and "29abcde" compare equal."""
    return re.sub(r"[^0-9a-z]", "", text.casefold())


# ---------------------------------------------------------------- layout


@dataclass
class Line:
    words: list[Word]

    @property
    def text(self) -> str:
        return " ".join(w.text for w in self.words)

    @property
    def bbox(self) -> BBox:
        box = self.words[0].bbox
        for w in self.words[1:]:
            box = box.union(w.bbox)
        return box


def _center(box: BBox) -> float:
    return (box.y0 + box.y1) / 2


def same_row(a: BBox, b: BBox) -> bool:
    """True when two boxes on the same page sit on one printed line."""
    if a.page != b.page:
        return False
    height = max(a.y1 - a.y0, b.y1 - b.y0, 1e-6)
    return abs(_center(a) - _center(b)) <= 0.6 * height


def _row(word: Word) -> float:
    """Where the word's line sits: from OCR on the straightened page when known, else the box's middle."""
    return word.row if word.row is not None else _center(word.bbox)


def _same_line(a: Word, b: Word) -> bool:
    height = max(a.bbox.y1 - a.bbox.y0, b.bbox.y1 - b.bbox.y0, 1e-6)
    return a.bbox.page == b.bbox.page and abs(_row(a) - _row(b)) <= 0.6 * height


def page_lines(words: list[Word]) -> list[Line]:
    """Group a page's words into lines, top to bottom, each left to right."""
    lines: list[Line] = []
    for word in sorted(words, key=lambda w: (w.bbox.page, _row(w), w.bbox.x0)):
        if lines and _same_line(lines[-1].words[-1], word):
            lines[-1].words.append(word)
        else:
            lines.append(Line([word]))
    for line in lines:
        line.words.sort(key=lambda w: w.bbox.x0)
    return lines


def page_text(words: list[Word]) -> str:
    return "\n".join(line.text for line in page_lines(words))
