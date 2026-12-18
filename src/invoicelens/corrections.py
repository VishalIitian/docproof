"""Corrections: a person fixes a value the model got wrong.

    invoicelens correct 3f2a9c1b7d4e total=1575 seller_gstin=27AAPFU0939F1ZV --note "checked against the PDF"

A correction:
- checks the new value against the schema (numbers must be numbers, dates YYYY-MM-DD)
- looks for the new value on the page, so it gets a box, and runs every check again (a corrected field counts as
  verified: a person looked at it, even where OCR can't find it)
- records each change (field, old value, new value, time, note): an audit trail that is only ever appended to
- sends the invoice back to "pending": a changed invoice needs a person's approval, even one approved before.
  A rejected invoice stays rejected.
- rebuilds the invoice's search index, so questions see the new values

Beyond fixing one invoice, every correction is a measured model error. `invoicelens corrections` counts them per
field, and `--export-labels` turns invoices a person approved into an eval set (`evals/run_eval.py --set`), so the
evals can move from synthetic invoices to real ones without labeling anything by hand.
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
from .models import ExtractionResult, Invoice, LineItem, flatten
from .providers import LLM
from .store import Store

PATH = re.compile(r"^(?:line_items\[(\d+)\]\.)?([a-z_]+)$")
NUMERIC = {"subtotal", "cgst", "sgst", "igst", "total", "quantity", "unit_price", "amount"}
CODES = {"seller_gstin", "buyer_gstin", "currency"}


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
    if field == "invoice_date":
        try:
            date.fromisoformat(value)
        except ValueError:
            raise CorrectionError(f"invoice_date must be YYYY-MM-DD, got {value!r}") from None
    return value


def apply_changes(invoice: Invoice, changes: dict[str, Any]) -> tuple[Invoice, list[tuple[str, Any, Any]]]:
    """The corrected invoice, and (path, old, new) for each value that actually changed."""
    data = invoice.model_dump()
    for path, value in changes.items():
        m = PATH.match(path)
        index, field = m.groups() if m else (None, "")
        if index is None:
            if field not in Invoice.model_fields or field == "line_items":
                raise CorrectionError(f"unknown field {path!r}")
            target = data
        else:
            if field not in LineItem.model_fields or int(index) >= len(data["line_items"]):
                raise CorrectionError(f"unknown field {path!r}")
            target = data["line_items"][int(index)]
        target[field] = _clean(field, value)
    try:
        new = Invoice.model_validate(data)
    except ValidationError as e:
        problems = []
        for err in e.errors():
            loc = "".join(f"[{p}]" if isinstance(p, int) else f".{p}" for p in err["loc"]).lstrip(".")
            problems.append(f"{loc}: {err['msg']}")
        raise CorrectionError("; ".join(problems)) from e
    before, after = flatten(invoice), flatten(new)
    return new, [(p, before.get(p), after.get(p)) for p in changes if before.get(p) != after.get(p)]


def correct(store: Store, doc_id: str, changes: dict[str, Any], llm: LLM | None = None,
            note: str | None = None) -> ExtractionResult:
    result, info = store.get(doc_id), store.document_info(doc_id)
    if result is None or info is None:
        raise KeyError(doc_id)
    invoice, diff = apply_changes(result.invoice, changes)
    if not diff:
        return result
    changed = {path for path, _, _ in diff}
    corrected = sorted(set(result.corrected) | changed)
    pages = store.load_pages(doc_id)  # None for documents stored before page words were kept
    if pages is not None:
        citations = grounding.ground(invoice, pages)
    else:
        citations = {p: c for p, c in result.citations.items() if p not in changed}
    results = checks.run_all(invoice)
    old_sanity = set(guardrails.sanity_warnings(result.invoice))
    new = result.model_copy(update={
        "invoice": invoice, "citations": citations, "checks": results, "corrected": corrected,
        "confidence": checks.score_confidence(invoice, citations, results, verified=set(corrected)),
        "warnings": [w for w in result.warnings if w not in old_sanity] + guardrails.sanity_warnings(invoice),
        "duplicates": duplicates.find(store, invoice, exclude=doc_id, before=info["created_at"]),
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
        fields += len(set(flatten(result.invoice)) | set(result.corrected))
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
    for d in store.list_documents():
        if d["review_status"] != "approved":
            continue
        original = store.original_file(d["id"])
        if original is None:
            skipped.append(f"{d['id']} ({d['filename']}): stored before original files were kept")
            continue
        result = store.get(d["id"])
        assert result is not None
        shutil.copyfile(original, out / "docs" / f"{d['id']}{original.suffix}")
        label = {**result.invoice.model_dump(),
                 "_meta": {"variant": "real", "special": None, "source": d["filename"], "corrected": result.corrected}}
        (out / "labels" / f"{d['id']}.json").write_text(json.dumps(label, indent=2, ensure_ascii=False))
        written += 1
    return written, skipped
