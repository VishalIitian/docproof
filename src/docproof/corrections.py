"""Corrections: a person fixes a value the model got wrong.

    docproof correct 3f2a9c1b7d4e total=1575 seller_gstin=27AAPFU0939F1ZV --note "checked against the PDF"

A correction:
- checks the new value against the schema (numbers must be numbers, dates YYYY-MM-DD)
- looks for the new value on the page, so it gets a box, and runs every check again (a corrected field counts as
  verified: a person looked at it, even where OCR can't find it)
- records each change (field, old value, new value, time, note): an audit trail that is only ever appended to
- sends the document back to "pending": a changed document needs a person's approval, even one approved before.
  A rejected document stays rejected.
- rebuilds the document's search index, so questions see the new values

Invoices and bank statements can be corrected (other documents have no fixed fields). Beyond fixing one document,
every correction is a measured model error. `docproof corrections` counts them per field, and `--export-labels`
turns invoices a person approved into an eval set (`evals/run_eval.py --set`), so the evals can move from synthetic
invoices to real ones without labeling anything by hand.
"""

from __future__ import annotations

import json
import re
import shutil
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from . import checks, duplicates, grounding, guardrails, rag
from .models import BankStatement, ExtractionResult, Invoice, LineItem, Transaction, flatten
from .providers import LLM
from .store import Store

PATH = re.compile(r"^(?:(line_items|transactions)\[(\d+)\]\.)?([a-z_]+)$")
NUMERIC = {"subtotal", "cgst", "sgst", "igst", "total", "quantity", "unit_price", "amount", "opening_balance",
           "closing_balance", "debit", "credit", "balance"}
CODES = {"seller_gstin", "buyer_gstin", "currency"}
DATES = {"invoice_date", "period_start", "period_end", "date"}
TABLES = {Invoice: ("line_items", LineItem), BankStatement: ("transactions", Transaction)}


class CorrectionError(ValueError):
    pass


def parse_pairs(pairs: list[str]) -> dict[str, str | None]:
    """["total=1575", "buyer_gstin="] -> {"total": "1575", "buyer_gstin": None} (an empty value clears a field)."""
    changes: dict[str, str | None] = {}
    for pair in pairs:
        path, sep, value = pair.partition("=")
        if not sep:
            raise CorrectionError(f"expected PATH=VALUE, got {pair!r}")
        changes[path.strip()] = value.strip() or None
    return changes


def _clean(field: str, value: Any) -> Any:
    if not isinstance(value, str):
        return value
    value = value.strip()
    if not value:
        return None
    if field in NUMERIC:
        return re.sub(r"^(?:rs\.?|inr|₹)\s*", "", value, flags=re.I).replace(",", "")  # "Rs. 1,575.00" -> "1575.00"
    if field in CODES:
        return value.upper().replace(" ", "")
    if field in DATES:
        try:
            date.fromisoformat(value)
        except ValueError:
            raise CorrectionError(f"{field} must be YYYY-MM-DD, got {value!r}") from None
    return value


def apply_changes[D: (Invoice, BankStatement)](original: D,
                                               changes: dict[str, Any]) -> tuple[D, list[tuple[str, Any, Any]]]:
    """The corrected invoice or statement, and (path, old, new) for each value that actually changed."""
    model = type(original)
    table, row_model = TABLES[model]
    data = original.model_dump()
    for path, value in changes.items():
        m = PATH.match(path)
        name, index, field = m.groups() if m else (None, None, "")
        if index is None:
            if field not in model.model_fields or field == table:
                raise CorrectionError(f"unknown field {path!r}")
            target = data
        else:
            if name != table or field not in row_model.model_fields or int(index) >= len(data[table]):
                raise CorrectionError(f"unknown field {path!r}")
            target = data[table][int(index)]
        target[field] = _clean(field, value)
    try:
        new = model.model_validate(data)
    except ValidationError as e:
        problems = []
        for err in e.errors():
            loc = "".join(f"[{p}]" if isinstance(p, int) else f".{p}" for p in err["loc"]).lstrip(".")
            problems.append(f"{loc}: {err['msg']}")
        raise CorrectionError("; ".join(problems)) from e
    before, after = flatten(original), flatten(new)
    return new, [(p, before.get(p), after.get(p)) for p in changes if before.get(p) != after.get(p)]


def correct(store: Store, doc_id: str, changes: dict[str, Any], llm: LLM | None = None,
            note: str | None = None) -> ExtractionResult:
    result, info = store.get(doc_id), store.document_info(doc_id)
    if result is None or info is None:
        raise KeyError(doc_id)
    original = result.data
    if original is None:
        raise CorrectionError("only invoices and bank statements have fields to correct; for other documents, "
                              "approve or reject them, or extract custom fields")
    data, diff = apply_changes(original, changes)
    if not diff:
        return result
    changed = {path for path, _, _ in diff}
    corrected = sorted(set(result.corrected) | changed)
    pages = store.load_pages(doc_id)  # None for documents stored before page words were kept
    if pages is not None:
        citations = grounding.ground(data, pages)
    else:
        citations = {p: c for p, c in result.citations.items() if p not in changed}
    results = checks.run_all(data)
    old_sanity = set(guardrails.sanity_warnings(original))
    is_invoice = isinstance(data, Invoice)
    new = result.model_copy(update={
        "invoice" if is_invoice else "statement": data, "citations": citations, "checks": results,
        "corrected": corrected,
        "confidence": checks.score_confidence(data, citations, results, verified=set(corrected)),
        "warnings": [w for w in result.warnings if w not in old_sanity] + guardrails.sanity_warnings(data),
        "duplicates": duplicates.find(store, data, exclude=doc_id, before=info["created_at"]) if is_invoice else [],
    })
    guardrails.finalize_review(new)
    status = "rejected" if info["review_status"] == "rejected" else "pending"
    store.update(doc_id, new, status, diff, note)
    rag.reindex_document(store, llm, doc_id, new, pages)
    updated = store.get(doc_id)
    assert updated is not None
    return updated


def summary(store: Store) -> dict[str, Any]:
    """What people corrected, and how often the model was right on the invoices a person approved."""
    rows = store.corrections()
    approved = [d for d in store.list_documents() if d["review_status"] == "approved"]
    fields = changed = 0
    for d in approved:
        result = store.get(d["id"])
        assert result is not None
        changed += len(result.corrected)
        fields += len(set(flatten(result.data)) | set(result.corrected))
    return {
        "corrections": len(rows),
        "invoices_corrected": len({r["doc_id"] for r in rows}),
        "by_field": dict(Counter(re.sub(r"\[\d+\]", "[]", r["path"]) for r in rows).most_common()),
        "approved_invoices": len(approved),
        "approved_fields": fields,
        "approved_fields_corrected": changed,
        "field_accuracy_on_approved": round(1 - changed / fields, 4) if fields else None,
    }


def export_labels(store: Store, out_dir: str | Path) -> tuple[int, list[str]]:
    """Every approved invoice becomes an eval case: out_dir/docs/<id>.<ext> and out_dir/labels/<id>.json, where the
    label is the invoice as a person approved it. Returns (written, skipped)."""
    out = Path(out_dir)
    (out / "docs").mkdir(parents=True, exist_ok=True)
    (out / "labels").mkdir(parents=True, exist_ok=True)
    written, skipped = 0, []
    for d in store.list_documents(doc_type="invoice"):
        if d["review_status"] != "approved":
            continue
        original = store.original_file(d["id"])
        if original is None:
            skipped.append(f"{d['id']} ({d['filename']}): stored before original files were kept")
            continue
        result = store.get(d["id"])
        assert result is not None
        shutil.copyfile(original, out / "docs" / f"{d['id']}{original.suffix}")
        assert result.invoice is not None
        label = {**result.invoice.model_dump(),
                 "_meta": {"variant": "real", "special": None, "source": d["filename"], "corrected": result.corrected}}
        (out / "labels" / f"{d['id']}.json").write_text(json.dumps(label, indent=2, ensure_ascii=False))
        written += 1
    return written, skipped
