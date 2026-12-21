"""Proof that a quote is on the page.

For every fact and every answer, the model must give the exact words on the page that state it. Code then looks for
those words among the page's words (from the PDF's text layer, or OCR for scans and photos) and returns where they
are, one box per printed line. A quote that isn't there was invented or paraphrased, and the claim resting on it is
flagged, not shown as fact.

Matching is fuzzy on purpose, but only a little: case, punctuation and spacing are ignored ("Rs.25,000/-" matches
"Rs. 25,000"), and OCR noise is tolerated up to a score of VERIFIED. Below WEAK the words are not on the page.

Numbers get a second, exact check: every number in a claim must appear in its quote (or in figures computed by
code). A claim that quotes "rent of Rs. 25,000" but says the rent is 26,000 fails, even though its quote is real.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Literal

from rapidfuzz import fuzz

from .models import BBox, Citation, Confidence, KeyFact, Page, QuoteMatch, Word
from .textutil import date_candidates, page_lines, parse_number

VERIFIED = 90.0  # the quote is on the page (allowing OCR noise)
WEAK = 75.0  # something close is on the page, but not those words
MIN_QUOTE_CHARS = 3

Status = Literal["verified", "weak", "not_found"]

_NUMBER_WORDS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
    "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
    "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
    "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90, "hundred": 100,
}
_NUMBERISH = re.compile(r"\(?[-₹$]?\s?\d(?:[\d,]*\d)?(?:\.\d+)?\)?%?")
_NOT_CLAIMS = re.compile(r"\[?\bS\d+\b\]?|\bpages?\s+\d+(?:\s*(?:,|and|to|-)\s*\d+)*", re.IGNORECASE)


def status(score: float) -> Status:
    return "verified" if score >= VERIFIED else "weak" if score >= WEAK else "not_found"


def norm(text: str) -> str:
    """Casefolded letters and digits, single-spaced: punctuation and spacing don't decide a match."""
    text = text.casefold().replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]|_", "", text)).strip()


# ---------------------------------------------------------------- finding a quote


@dataclass
class _Span:
    start: int
    end: int
    word: Word
    line: int


@dataclass
class _PageIndex:
    number: int
    text: str  # normalized words in reading order, single spaces
    spans: list[_Span]


def _index(page: Page) -> _PageIndex:
    parts: list[str] = []
    spans: list[_Span] = []
    pos = 0
    for line_no, line in enumerate(page_lines(page.words)):
        for word in line.words:
            t = norm(word.text)
            if not t:
                continue
            spans.append(_Span(pos, pos + len(t), word, line_no))
            parts.append(t)
            pos += len(t) + 1
    return _PageIndex(page.number, " ".join(parts), spans)


class QuoteFinder:
    """Finds quotes on a document's pages. Indexes each page once, so many quotes can be checked cheaply."""

    def __init__(self, pages: list[Page]):
        self.pages = {p.number: _index(p) for p in pages}

    def find(self, quote: str, page_hint: int | None = None) -> QuoteMatch | None:
        """The best place on the pages for `quote` (the hinted page first), or None if nothing scores WEAK."""
        q = norm(quote)
        if len(q) < MIN_QUOTE_CHARS:
            return None
        order = sorted(self.pages, key=lambda n: n != page_hint)
        best: QuoteMatch | None = None
        for n in order:
            match = self._find_on(self.pages[n], q)
            if match and (best is None or match.score > best.score):
                best = match
                if match.score >= 99.5:
                    break
        return best

    @staticmethod
    def _find_on(index: _PageIndex, q: str) -> QuoteMatch | None:
        if not index.text:
            return None
        if len(q) <= len(index.text):
            alignment = fuzz.partial_ratio_alignment(q, index.text, score_cutoff=WEAK)
            if alignment is None:
                return None
            score, start, end = alignment.score, alignment.dest_start, alignment.dest_end
        else:  # the quote is longer than all the text on the page
            score = fuzz.ratio(q, index.text)
            if score < WEAK:
                return None
            start, end = 0, len(index.text)
        hit = [s for s in index.spans if s.end > start and s.start < end]
        if not hit:
            return None
        boxes: list[BBox] = []
        line = None
        for s in hit:
            if s.line != line:
                boxes.append(s.word.bbox)
                line = s.line
            else:
                boxes[-1] = boxes[-1].union(s.word.bbox)
        return QuoteMatch(page=index.number, text=" ".join(s.word.text for s in hit), score=round(score, 1),
                          boxes=boxes)


# ---------------------------------------------------------------- numbers and values


def numbers_in(text: str) -> set[float]:
    """Every number written in the text: "Rs. 1,50,000" gives 150000; "01/03/2026" gives 1, 3 and 2026 (its parts);
    "two months" gives 2."""
    out: set[float] = set()
    for token in _NUMBERISH.findall(text):
        value = parse_number(token.replace(" ", "").rstrip("%"))
        if value is not None:
            out.add(abs(value))
    out.update(float(d) for d in re.findall(r"\d+", text))
    out.update(float(_NUMBER_WORDS[w]) for w in re.findall(r"[a-z]+", text.casefold()) if w in _NUMBER_WORDS)
    return out


def _claim_tokens(text: str) -> dict[str, float]:
    """{token as written: number} for each number a sentence asserts. Source ids (S2) and page references (page 3)
    are not claims about the document."""
    text = _NOT_CLAIMS.sub(" ", text)
    out: dict[str, float] = {}
    for token in _NUMBERISH.findall(text):
        value = parse_number(token.replace(" ", "").rstrip("%"))
        if value is not None:
            out[token.strip("() -").rstrip("%")] = abs(value)
    return out


def claim_numbers(text: str) -> set[float]:
    """The numbers a sentence asserts."""
    return set(_claim_tokens(text).values())


def unsupported_numbers(claim: str, quotes: list[str], computed: Any = None) -> list[str]:
    """Numbers in the claim, as written there, that are in none of its quotes and none of the computed figures."""
    allowed: set[float] = set()
    for quote in quotes:
        allowed |= numbers_in(quote)
    allowed |= _computed_numbers(computed)
    return [token for token, n in _claim_tokens(claim).items() if not any(abs(n - a) < 0.005 for a in allowed)]


def differing_numbers(quote: str, page_text: str) -> tuple[list[str], list[str]]:
    """The numbers in the quote that the page text it matched doesn't have, and the page text's numbers that the
    quote doesn't have, as written. A quote can match a page closely and still get a number wrong ("Rs. 26,000" for
    "Rs. 25,000"), or the model can read a number right off a scan that OCR misread ("1944" where OCR has "1044")."""
    on_page = numbers_in(page_text)
    ours = [t for t, n in _claim_tokens(quote).items() if not any(abs(n - p) < 0.005 for p in on_page)]
    if not ours:
        return [], []
    in_quote = numbers_in(quote)
    theirs = [t for t, n in _claim_tokens(page_text).items() if not any(abs(n - q) < 0.005 for q in in_quote)]
    return ours, theirs


def _computed_numbers(value: Any) -> set[float]:
    if isinstance(value, bool) or value is None:
        return set()
    if isinstance(value, int | float):
        return {abs(float(value))}
    if isinstance(value, str):
        return numbers_in(value)
    if isinstance(value, dict):
        return set().union(*(_computed_numbers(v) for v in value.values())) if value else set()
    if isinstance(value, list):
        return set().union(*(_computed_numbers(v) for v in value)) if value else set()
    return set()


def value_in_quote(value: Any, quote: str) -> bool:
    """Does the quote actually contain the value? A number must appear in it exactly, a date in any printed form,
    text closely."""
    if value is None:
        return False
    if isinstance(value, bool):
        return True
    if isinstance(value, int | float):
        return any(abs(abs(float(value)) - n) < 0.005 for n in numbers_in(quote))
    text = str(value).strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        tokens = quote.split()
        windows = {" ".join(tokens[i:i + n]) for n in range(1, 5) for i in range(len(tokens))}
        return any(text in date_candidates(w) for w in windows)
    v, q = norm(text), norm(quote)
    if not v:
        return False
    # Numbers decide exactly: fuzzy text alone would let "Rs. 1,25,000" pass for a quote that says "Rs. 25,000".
    wanted = claim_numbers(text) or numbers_in(text)
    if wanted:
        have = numbers_in(quote)
        if not all(any(abs(n - h) < 0.005 for h in have) for n in wanted):
            return False
    threshold = WEAK if wanted else VERIFIED  # with the numbers proven, allow "11 months" for "eleven (11) months"
    if len(v) > len(q):
        return fuzz.ratio(v, q) >= threshold
    return fuzz.partial_ratio(v, q) >= threshold


# ---------------------------------------------------------------- key facts


def verify_facts(facts: list[KeyFact], pages: list[Page]) -> tuple[dict[str, Citation], dict[str, Confidence]]:
    """Find each key fact's quote on the page. high: the quote is there and contains the value. medium: something
    close to the quote is there (OCR noise, a small slip) and it contains the value. low: the quote isn't on the
    page, or the value isn't in it."""
    finder = QuoteFinder(pages)
    citations: dict[str, Citation] = {}
    confidence: dict[str, Confidence] = {}
    for i, fact in enumerate(facts):
        path = f"key_facts[{i}]"
        match = finder.find(fact.quote, fact.page)
        if match is None:
            confidence[path] = "low"
            continue
        citations[path] = Citation(path=path, text=match.text, bbox=match.bbox)
        holds = value_in_quote(fact.value, match.text)
        confidence[path] = "low" if not holds else "high" if status(match.score) == "verified" else "medium"
    return citations, confidence
