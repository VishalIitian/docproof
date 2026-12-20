"""Custom fields: pull the values you choose out of any stored document, each proven on the page.

    docproof fields templates
    docproof fields extract rent_agreement 3f2a9c1b7d4e 9a8b7c6d5e4f        # a template, on stored documents
    docproof fields extract --field "rent:money:monthly rent" --field "lock_in:text:lock-in period" 3f2a9c1b7d4e
    docproof fields export rent_agreement --out rents.xlsx                    # one row per document

You define fields (a name, a type, and a description of what to look for) or pick a template. The model fills them in
through a JSON schema built from your fields, and for each value gives the words on the page that state it. Code
then checks each one: the quote must be on the page, the value must be in the quote (numbers exactly), and the value
must have its type (a date is a real date). Each value comes back:

- verified: the quote is on the page and contains the value. It has a box.
- weak: something close to the quote is on the page (OCR noise, or a small slip), and it contains the value.
- unverified: no quote, a quote that isn't on the page, or a quote that doesn't contain the value. Check it by hand.
- missing: the model says the document doesn't state it. Nothing to check.

Turning 40 rent agreements into a spreadsheet is the use: the column of statuses says which cells a person needs to
look at, instead of all of them.
"""

from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from .export import XLSX, write_csv, write_xlsx
from .llm import SECURITY, build_parts, call
from .models import BBox, Usage
from .providers import LLM
from .quotes import QuoteFinder, status, value_in_quote
from .store import Store

MAX_FIELDS = 30
FieldType = Literal["text", "number", "money", "date", "boolean"]
FieldStatus = Literal["verified", "weak", "unverified", "missing"]
_JSON_TYPES = {"text": "string", "number": "number", "money": "number", "date": "string", "boolean": "boolean"}


class FieldSpec(BaseModel):
    name: str = Field(description="snake_case, for example monthly_rent")
    type: FieldType = "text"
    description: str = Field("", max_length=300, description="what to look for")

    @field_validator("name")
    @classmethod
    def _snake_case(cls, v: str) -> str:
        if not re.fullmatch(r"[a-z][a-z0-9_]{0,39}", v):
            raise ValueError("field names are snake_case: a-z, 0-9 and _, starting with a letter, at most 40 long")
        return v


class FieldSet(BaseModel):
    name: str
    description: str = ""
    fields: list[FieldSpec] = Field(min_length=1, max_length=MAX_FIELDS)

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        if not re.fullmatch(r"[a-z][a-z0-9_]{0,39}", v):
            raise ValueError("a field set name is snake_case, at most 40 long")
        return v

    @field_validator("fields")
    @classmethod
    def _unique(cls, v: list[FieldSpec]) -> list[FieldSpec]:
        if len({f.name for f in v}) != len(v):
            raise ValueError("field names must be unique")
        return v


def _set(name: str, description: str, *fields: tuple[str, FieldType, str]) -> FieldSet:
    return FieldSet(name=name, description=description,
                    fields=[FieldSpec(name=n, type=t, description=d) for n, t, d in fields])


TEMPLATES: dict[str, FieldSet] = {s.name: s for s in [
    _set("rent_agreement", "Residential rent or leave-and-licence agreements",
         ("landlord", "text", "the owner or licensor"), ("tenant", "text", "the tenant or licensee"),
         ("property_address", "text", "the address of the rented property"),
         ("start_date", "date", "when the term starts"), ("term", "text", "how long the agreement runs"),
         ("monthly_rent", "money", "rent per month"), ("security_deposit", "money", "the refundable deposit"),
         ("rent_due_day", "text", "when each month's rent is due"),
         ("rent_increase", "text", "any escalation of the rent"),
         ("lock_in_period", "text", "a period during which neither party may end it"),
         ("notice_period", "text", "notice needed to end the agreement")),
    _set("offer_letter", "Job offer or appointment letters",
         ("company", "text", "the employer"), ("candidate", "text", "the person offered the job"),
         ("designation", "text", "the job title"), ("joining_date", "date", "the start date"),
         ("annual_ctc", "money", "cost to company per year"), ("fixed_pay", "money", "fixed pay per year"),
         ("variable_pay", "money", "variable or bonus pay per year"),
         ("probation_period", "text", "how long probation lasts"),
         ("notice_period", "text", "notice either side must give"), ("location", "text", "place of work"),
         ("offer_valid_until", "date", "the date by which the offer must be accepted")),
    _set("insurance_policy", "Insurance policy schedules",
         ("insurer", "text", "the insurance company"), ("policy_number", "text", "the policy number"),
         ("insured", "text", "the insured person or policyholder"), ("start_date", "date", "cover starts"),
         ("end_date", "date", "cover ends"), ("sum_insured", "money", "the sum insured or cover amount"),
         ("premium", "money", "the total premium payable"), ("deductible", "money", "deductible or co-payment"),
         ("nominee", "text", "the nominee")),
    _set("loan_agreement", "Loan or credit facility agreements",
         ("lender", "text", "who lends"), ("borrower", "text", "who borrows"),
         ("loan_amount", "money", "the principal sanctioned"), ("interest_rate", "text", "the rate of interest"),
         ("tenure", "text", "the repayment period"), ("emi", "money", "the monthly instalment"),
         ("first_emi_date", "date", "when repayment starts"),
         ("prepayment_charges", "text", "charges for paying early"), ("collateral", "text", "any security given")),
]}


class FieldValue(BaseModel):
    name: str
    type: FieldType
    value: Any = None
    quote: str | None = None  # the words the model says state it
    page: int | None = None
    status: FieldStatus
    problem: str | None = None
    matched: str | None = None  # the words actually found on the page
    boxes: list[BBox] = Field(default_factory=list)

    @property
    def bbox(self) -> BBox | None:
        if not self.boxes:
            return None
        box = self.boxes[0]
        for b in self.boxes[1:]:
            box = box.union(b) if b.page == box.page else box
        return box


class FieldResult(BaseModel):
    document_id: str
    field_set: str
    values: list[FieldValue]
    usage: Usage = Field(default_factory=Usage)

    @property
    def needs_checking(self) -> list[str]:
        return [v.name for v in self.values if v.status in ("weak", "unverified")]


FIELDS_SYSTEM = """You fill in fields from a document. The user sends the page images, the PDF's text layer when it \
has one, and the fields to fill.

For each field:
- value: as printed. Numbers and money as plain numbers without currency symbols or separators ("Rs. 1,50,000" is \
150000). Dates as YYYY-MM-DD (Indian documents print the day first: 01/04/2026 is 1 April 2026). Booleans only when \
the document says so outright. Text copied as printed, short.
- quote: the words on the page that state the value, copied exactly as printed: no paraphrase, no "...", no \
corrected typos. Keep it short (the line or clause that contains the value); it must contain the value.
- page: the page the quote is on.
If the document doesn't state a field, set value, quote and page to null. Never guess, and never compute a value \
that is not printed.

""" + SECURITY


def resolve(field_set: str | FieldSet | None = None, fields: list[FieldSpec] | None = None) -> FieldSet:
    """A template by name, a FieldSet as is, or ad-hoc fields (named "custom")."""
    if isinstance(field_set, FieldSet):
        return field_set
    if fields:
        return FieldSet(name=field_set or "custom", fields=fields)
    if field_set in TEMPLATES:
        return TEMPLATES[field_set]
    raise ValueError(f"no template {field_set!r}; templates: {', '.join(TEMPLATES)}; or give fields")


def schema_for(fs: FieldSet) -> dict:
    """A strict JSON schema with one {value, quote, page} object per field, typed by the field's type."""
    props = {}
    for f in fs.fields:
        props[f.name] = {
            "type": "object", "description": f.description or f.name,
            "properties": {"value": {"type": [_JSON_TYPES[f.type], "null"]}, "quote": {"type": ["string", "null"]},
                           "page": {"type": ["integer", "null"]}},
            "required": ["value", "quote", "page"], "additionalProperties": False}
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


class _Answer(BaseModel):
    model_config = {"extra": "allow"}  # one key per field; checked against the field set below


def extract_fields(store: Store, doc_id: str, field_set: FieldSet, llm: LLM, save: bool = True) -> FieldResult:
    pages = store.load_pages(doc_id)
    if pages is None:
        raise ValueError(f"no stored pages for document {doc_id}")
    wanted = "\n".join(f"- {f.name} ({f.type}): {f.description or f.name}" for f in field_set.fields)
    parts = build_parts(pages, f"Fill in these fields:\n{wanted}")
    answer, usage = call(llm, FIELDS_SYSTEM, parts, _Answer, "fields", max_tokens=6000, schema=schema_for(field_set))
    data = answer.model_dump()
    finder = QuoteFinder(pages)
    values = [verify(f, data.get(f.name) or {}, finder) for f in field_set.fields]
    result = FieldResult(document_id=doc_id, field_set=field_set.name, values=values, usage=usage)
    if save:
        store.save_field_values(doc_id, field_set.name, [
            {**v.model_dump(include={"name", "value", "quote", "page", "status"}), "bbox": v.bbox} for v in values])
    return result


def verify(spec: FieldSpec, raw: dict[str, Any], finder: QuoteFinder) -> FieldValue:
    value, quote, page = raw.get("value"), raw.get("quote"), raw.get("page")
    base = {"name": spec.name, "type": spec.type, "value": value, "quote": quote, "page": page}
    if value is None or value == "":
        return FieldValue(**{**base, "value": None}, status="missing")
    problem = _type_problem(spec.type, value)
    if problem:
        return FieldValue(**base, status="unverified", problem=problem)
    if not quote:
        return FieldValue(**base, status="unverified", problem="no quote given")
    match = finder.find(quote, page if isinstance(page, int) else None)
    if match is None:
        return FieldValue(**base, status="unverified", problem="the quote is not on the page")
    found = {"matched": match.text, "boxes": match.boxes, "page": match.page}
    if spec.type != "boolean" and not value_in_quote(value, match.text):
        return FieldValue(**base | found, status="unverified", problem="the value is not in the quote")
    if status(match.score) != "verified":
        return FieldValue(**base | found, status="weak",
                          problem=f"the quote only roughly matches the page ({match.score:.0f}/100)")
    return FieldValue(**base | found, status="verified")


def _type_problem(kind: FieldType, value: Any) -> str | None:
    if kind in ("number", "money") and (isinstance(value, bool) or not isinstance(value, int | float)):
        return f"expected a number, got {value!r}"
    if kind == "date":
        try:
            date.fromisoformat(str(value))
        except ValueError:
            return f"expected a YYYY-MM-DD date, got {value!r}"
    if kind == "boolean" and not isinstance(value, bool):
        return f"expected true or false, got {value!r}"
    return None


def extract_many(store: Store, doc_ids: list[str], field_set: FieldSet, llm: LLM,
                 workers: int = 4) -> list[FieldResult | str]:
    """The same fields from many documents, a few at a time. A document that fails gives its error message."""
    def one(doc_id: str) -> FieldResult | str:
        try:
            return extract_fields(store, doc_id, field_set, llm)
        except Exception as e:  # one bad document must not lose the rest
            return f"{doc_id}: {type(e).__name__}: {e}"

    with ThreadPoolExecutor(max_workers=max(1, min(workers, len(doc_ids)))) as pool:
        return list(pool.map(one, doc_ids))


# ---------------------------------------------------------------- the table


def table(store: Store, field_set: str) -> tuple[list[tuple[str, str]], list[dict[str, Any]], list[dict[str, Any]]]:
    """One row per document (its values, and which need checking) and one row per value (with its evidence)."""
    rows = store.field_values(field_set)
    if not rows:
        raise ValueError(f"no values extracted for {field_set!r} yet")
    names = list(dict.fromkeys(r["name"] for r in rows))
    docs = {d["id"]: d for d in store.list_documents()}
    by_doc: dict[str, dict[str, Any]] = {}
    for r in rows:
        d = docs.get(r["doc_id"], {})
        rec = by_doc.setdefault(r["doc_id"], {"document_id": r["doc_id"], "filename": d.get("filename"),
                                              "title": d.get("title"), "_check": []})
        rec[r["name"]] = r["value"]
        if r["status"] in ("weak", "unverified"):
            rec["_check"].append(r["name"])
    records = [{**rec, "needs_checking": ", ".join(rec.pop("_check"))} for rec in by_doc.values()]
    columns = ([("Document ID", "document_id"), ("File", "filename"), ("Title", "title")]
               + [(n.replace("_", " ").capitalize(), n) for n in names] + [("Needs checking", "needs_checking")])
    evidence = [{"document_id": r["doc_id"], "field": r["name"], "value": r["value"], "status": r["status"],
                 "page": r["page"], "quote": r["quote"]} for r in rows]
    return columns, records, evidence


EVIDENCE_COLUMNS = [("Document ID", "document_id"), ("Field", "field"), ("Value", "value"), ("Status", "status"),
                    ("Page", "page"), ("Quote", "quote")]


def export_table(store: Store, field_set: str, fmt: str = "xlsx") -> tuple[bytes, str, str]:
    """(data, filename, media type). xlsx has a second sheet with every value's status and quote."""
    columns, records, evidence = table(store, field_set)
    if fmt == "csv":
        return write_csv(columns, records), f"{field_set}.csv", "text/csv"
    if fmt != "xlsx":
        raise ValueError("format must be xlsx or csv")
    return (write_xlsx([(field_set[:31], columns, records), ("Evidence", EVIDENCE_COLUMNS, evidence)]),
            f"{field_set}.xlsx", XLSX)
