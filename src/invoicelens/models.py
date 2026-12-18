"""Data shared by every stage.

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


class Duplicate(BaseModel):
    """An earlier stored invoice that this one may repeat."""
    document_id: str
    reason: str  # "same seller and invoice number" or "same seller, date and total"
    invoice_number: str | None = None
    invoice_date: str | None = None
    total: float | None = None


class ExtractionResult(BaseModel):
    invoice: Invoice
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


def flatten(invoice: Invoice) -> dict[str, Any]:
    """{path: value} for every non-null scalar in the invoice, e.g. {"total": 1575.0, "line_items[0].amount": 500.0}."""
    out: dict[str, Any] = {}

    def walk(value: Any, path: str) -> None:
        if isinstance(value, BaseModel):
            for name in type(value).model_fields:
                walk(getattr(value, name), f"{path}.{name}" if path else name)
        elif isinstance(value, list):
            for i, item in enumerate(value):
                walk(item, f"{path}[{i}]")
        elif value is not None:
            out[path] = value

    walk(invoice, "")
    return out
