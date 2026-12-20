"""Data shared by every stage.

A document is one of three types. Invoices and bank statements have a fixed schema with arithmetic that code can
check; anything else (a rent agreement, an offer letter, a policy) gets a title, a summary and key facts, each with
the exact words on the page that state it. Custom fields (fields.py) and questions (rag.py) work on every type.

Boxes are normalized to the page: (0, 0) is the top-left corner and (1, 1) the bottom-right, so they don't depend
on the DPI a page was rendered at. Fields are referred to by path: "total", "line_items[2].amount".
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from PIL import Image
from pydantic import BaseModel, Field

# ---------------------------------------------------------------- pages


class BBox(BaseModel):
    page: int = Field(description="1-based page number")
    x0: float
    y0: float
    x1: float
    y1: float

    def union(self, other: BBox) -> BBox:
        """The smallest box covering both (for values that span several words)."""
        if other.page != self.page:
            raise ValueError("cannot join boxes from different pages")
        return BBox(page=self.page, x0=min(self.x0, other.x0), y0=min(self.y0, other.y0),
                    x1=max(self.x1, other.x1), y1=max(self.y1, other.y1))


class Word(BaseModel):
    text: str
    bbox: BBox
    # OCR words only: the word's height on the straightened page (0 at the top, 1 at the bottom). On a tilted photo
    # the boxes are tilted with it, and sorting them by height would mix neighbouring lines; this keeps them apart.
    row: float | None = None


@dataclass
class Page:
    number: int  # 1-based
    image: Image.Image  # the rendered page, RGB
    words: list[Word] = field(default_factory=list)
    words_source: Literal["text_layer", "ocr", "none"] = "none"


# ---------------------------------------------------------------- what we extract


class LineItem(BaseModel):
    description: str
    hsn_sac: str | None = Field(None, description="HSN or SAC code, if printed")
    quantity: float | None = None
    unit_price: float | None = None
    amount: float = Field(description="The line's total as printed")


class Invoice(BaseModel):
    invoice_number: str | None = None
    invoice_date: str | None = Field(None, description="ISO 8601 date, YYYY-MM-DD")
    seller_name: str | None = None
    seller_gstin: str | None = None
    buyer_name: str | None = None
    buyer_gstin: str | None = None
    currency: str | None = Field(None, description="ISO 4217 code, for example INR")
    line_items: list[LineItem] = Field(default_factory=list)
    subtotal: float | None = Field(None, description="Total before tax")
    cgst: float | None = None
    sgst: float | None = None
    igst: float | None = None
    total: float | None = Field(None, description="Grand total payable")


class Transaction(BaseModel):
    date: str | None = Field(None, description="ISO 8601 date, YYYY-MM-DD")
    description: str = Field(description="the narration as printed")
    debit: float | None = Field(None, description="money out (withdrawal), as a positive number")
    credit: float | None = Field(None, description="money in (deposit), as a positive number")
    balance: float | None = Field(None, description="the running balance printed on the row")


class BankStatement(BaseModel):
    bank_name: str | None = None
    account_holder: str | None = None
    account_number: str | None = Field(None, description="as printed (often partly masked)")
    period_start: str | None = Field(None, description="ISO 8601 date, YYYY-MM-DD")
    period_end: str | None = Field(None, description="ISO 8601 date, YYYY-MM-DD")
    currency: str | None = Field(None, description="ISO 4217 code, for example INR")
    opening_balance: float | None = None
    closing_balance: float | None = None
    transactions: list[Transaction] = Field(default_factory=list)


DocType = Literal["invoice", "bank_statement", "other"]
DOC_TYPES: tuple[DocType, ...] = ("invoice", "bank_statement", "other")


class KeyFact(BaseModel):
    label: str = Field(description="what the fact is, for example 'Monthly rent' or 'Notice period'")
    value: str = Field(description="the value as printed")
    quote: str = Field(description="the words on the page that state it, copied exactly, at most about 25 words")
    page: int = Field(description="1-based page number of the quote")


class Overview(BaseModel):
    """The first read of any document: what it is, and the facts that matter in it."""
    doc_type: DocType
    title: str = Field(description="a short title, for example 'Rent agreement, Flat 302, Pune'")
    summary: str = Field(description="two or three sentences on what the document says")
    key_facts: list[KeyFact] = Field(description="the facts a reader would look for, at most 12")


# ---------------------------------------------------------------- what we return

Confidence = Literal["high", "medium", "low"]


class Citation(BaseModel):
    path: str  # "total", "line_items[2].amount"
    text: str  # the words on the page that matched
    bbox: BBox


class CheckResult(BaseModel):
    name: str
    passed: bool
    fields: list[str]  # paths the check covers
    detail: str = ""


class Usage(BaseModel):
    model: str = ""
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float | None = None  # reported by FastRouter; None when the provider doesn't say
    seconds: float = 0.0

    def __add__(self, other: Usage) -> Usage:
        costs = [c for c in (self.cost_usd, other.cost_usd) if c is not None]
        return Usage(model=self.model or other.model, calls=self.calls + other.calls,
                     input_tokens=self.input_tokens + other.input_tokens,
                     output_tokens=self.output_tokens + other.output_tokens,
                     cost_usd=sum(costs) if costs else None, seconds=self.seconds + other.seconds)


class QuoteMatch(BaseModel):
    """Where a quote was found on the page (see quotes.py)."""
    page: int
    text: str  # the words on the page that matched
    score: float  # 0-100, how closely they match the quote
    boxes: list[BBox]  # one box per printed line the quote spans

    @property
    def bbox(self) -> BBox:
        box = self.boxes[0]
        for b in self.boxes[1:]:
            box = box.union(b)
        return box


class Duplicate(BaseModel):
    """An earlier stored invoice that this one may repeat."""
    document_id: str
    reason: str  # "same seller and invoice number" or "same seller, date and total"
    invoice_number: str | None = None
    invoice_date: str | None = None
    total: float | None = None


class ExtractionResult(BaseModel):
    doc_type: DocType = "invoice"  # results stored before other types existed are invoices
    title: str | None = None
    summary: str | None = None
    key_facts: list[KeyFact] = Field(default_factory=list)  # their citations are "key_facts[i]"
    invoice: Invoice | None = None
    statement: BankStatement | None = None
    citations: dict[str, Citation] = Field(default_factory=dict)
    checks: list[CheckResult] = Field(default_factory=list)
    confidence: dict[str, Confidence] = Field(default_factory=dict)
    needs_review: bool = False
    review_reasons: list[str] = Field(default_factory=list)
    injection_flags: list[str] = Field(default_factory=list)  # text on the page that tried to instruct the model
    pages: int = 0
    document_id: str | None = None  # set once the result is stored
    usage: Usage = Field(default_factory=Usage)
    warnings: list[str] = Field(default_factory=list)
    duplicates: list[Duplicate] = Field(default_factory=list)
    corrected: list[str] = Field(default_factory=list)  # paths a person changed (see corrections.py)
    review_status: str | None = None  # filled in by Store.get: pending, not_needed, approved or rejected

    @property
    def data(self) -> Invoice | BankStatement | None:
        """The typed data of an invoice or bank statement; None for other documents."""
        if self.doc_type == "invoice":
            return self.invoice
        if self.doc_type == "bank_statement":
            return self.statement
        return None


def flatten(data: BaseModel | None) -> dict[str, Any]:
    """{path: value} for every non-null scalar, e.g. {"total": 1575.0, "line_items[0].amount": 500.0}."""
    out: dict[str, Any] = {}
    if data is None:
        return out

    def walk(value: Any, path: str) -> None:
        if isinstance(value, BaseModel):
            for name in type(value).model_fields:
                walk(getattr(value, name), f"{path}.{name}" if path else name)
        elif isinstance(value, list):
            for i, item in enumerate(value):
                walk(item, f"{path}[{i}]")
        elif value is not None:
            out[path] = value

    walk(data, "")
    return out
