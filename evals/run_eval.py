"""Score invoicelens on the labeled invoices in evals/.

    uv run python evals/generate.py                       # once: make the synthetic invoices and their labels
    uv run python evals/run_eval.py --model claude-haiku-5-5
    uv run python evals/run_eval.py --set evals/real          # invoices people approved (invoicelens corrections)

For every invoice it measures field accuracy, whether each citation points at the right place on the page, whether
the confidence tiers mean something, and whether review catches the errors. Results go to
evals/results/<model>.json (per document) and evals/results/<model>.md (summary).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from rapidfuzz import fuzz

from invoicelens import pipeline
from invoicelens.ingest import SUPPORTED_SUFFIXES
from invoicelens.models import ExtractionResult, Invoice, flatten
from invoicelens.providers import default_model, get_llm
from invoicelens.textutil import compact, norm_text

HERE = Path(__file__).parent
CODES = {"invoice_number", "seller_gstin", "buyer_gstin", "hsn_sac", "invoice_date", "currency"}


def score_field(path: str, expected: Any, got: Any) -> bool:
    """Numbers within 0.01; codes and dates exactly (ignoring case, spaces and punctuation); names and descriptions
    by fuzzy match (90+), so "Acme Traders." and "ACME TRADERS" both count. A missing value is wrong, and so is a
    value where the label has none."""
    if expected is None or got is None:
        return expected is None and got is None
    if isinstance(expected, int | float) and not isinstance(expected, bool):
        return isinstance(got, int | float) and abs(float(got) - float(expected)) <= 0.01
    field = path.rsplit(".", 1)[-1]
    if field in CODES:
        return compact(str(got)) == compact(str(expected))
    return fuzz.ratio(norm_text(str(got)), norm_text(str(expected))) >= 90


def align_items(expected: Invoice, got: Invoice) -> list:
    """For each labeled line item, the extracted item with the closest description (or None), so one missed row
    doesn't shift every row after it."""
    remaining = list(got.line_items)
    ordered = []
    for item in expected.line_items:
        best = max(remaining, key=lambda g: fuzz.ratio(norm_text(g.description), norm_text(item.description)),
                   default=None)
        if best is not None and fuzz.ratio(norm_text(best.description), norm_text(item.description)) >= 60:
            remaining.remove(best)
            ordered.append(best)
        else:
            ordered.append(None)
    return ordered


def compare(expected: Invoice, got: Invoice) -> list[dict]:
    rows = []
    ordered = align_items(expected, got)
    exp_flat = flatten(expected.model_copy(update={"line_items": []}))
    got_flat = flatten(got.model_copy(update={"line_items": []}))
    for path in sorted(set(exp_flat) | set(got_flat)):
        rows.append({"path": path, "expected": exp_flat.get(path), "got": got_flat.get(path), "got_path": path})
    for i, item in enumerate(expected.line_items):
        match = ordered[i]
        match_index = got.line_items.index(match) if match is not None else None
        for field in ("description", "quantity", "unit_price", "amount"):
            rows.append({"path": f"line_items[{i}].{field}", "expected": getattr(item, field),
                         "got": getattr(match, field) if match is not None else None,
                         "got_path": f"line_items[{match_index}].{field}" if match is not None else None})
    matched = {id(m) for m in ordered if m is not None}
    for j, extra in enumerate(got.line_items):
        if id(extra) not in matched:
            rows.append({"path": f"extra line item {j}", "expected": None, "got": extra.description, "got_path": None})
    for row in rows:
        row["correct"] = score_field(row["path"], row["expected"], row["got"])
    return [r for r in rows if r["expected"] is not None or r["got"] is not None]


def citation_ok(result: ExtractionResult, got_path: str | None, box: list[float] | None) -> bool | None:
    """Does the citation's centre fall inside the labeled box (with a small margin for scans)? None: not checkable."""
    if box is None or got_path is None:
        return None
    citation = result.citations.get(got_path)
    if citation is None:
        return False
    cx, cy = (citation.bbox.x0 + citation.bbox.x1) / 2, (citation.bbox.y0 + citation.bbox.y1) / 2
    x0, y0, x1, y1 = box
    margin = 0.015
    return x0 - margin <= cx <= x1 + margin and y0 - margin <= cy <= y1 + margin


def evaluate(label_path: Path, model: str) -> dict:
    label = json.loads(label_path.read_text())
    docs = label_path.parent.parent / "docs"
    doc = next((docs / f"{label_path.stem}{s}" for s in sorted(SUPPORTED_SUFFIXES)
                if (docs / f"{label_path.stem}{s}").exists()), None)
    if doc is None:
        return {"name": label_path.stem, "error": "document missing: run evals/generate.py"}
    try:
        result = pipeline.extract(doc, llm=get_llm(model))
    except Exception as e:  # one failure shouldn't stop the run
        return {"name": label_path.stem, "error": f"{type(e).__name__}: {e}"}
    expected = Invoice.model_validate(label)
    rows = compare(expected, result.invoice)
    boxes = label.get("_boxes", {})
    for row in rows:
        row["tier"] = result.confidence.get(row["got_path"]) if row["got_path"] else None
        row["citation_ok"] = citation_ok(result, row["got_path"], boxes.get(row["path"])) if row["correct"] else None
    meta = label.get("_meta", {})
    return {
        "name": label_path.stem, "variant": meta.get("variant"), "special": meta.get("special"),
        "rows": rows, "needs_review": result.needs_review, "review_reasons": result.review_reasons,
        "failed_checks": [c.name for c in result.checks if not c.passed],
        "injection_flagged": bool(result.injection_flags),
        "total_correct": any(r["path"] == "total" and r["correct"] for r in rows),
        "cost_usd": result.usage.cost_usd, "seconds": result.usage.seconds,
        "tokens": result.usage.input_tokens + result.usage.output_tokens,
    }


def pct(a: int, b: int) -> str:
    return f"{a / b:.1%} ({a}/{b})" if b else "n/a"


def summarize(model: str, docs: list[dict]) -> str:
    ok = [d for d in docs if "error" not in d]
    normal = [d for d in ok if not d["special"]]
    rows = [r for d in normal for r in d["rows"]]
    lines = [f"# Eval: {model}", "", f"{len(docs)} invoices ({len(docs) - len(ok)} failed to run).", "",
             "| Metric | Result |", "|---|---|"]

    def add(name: str, value: str) -> None:
        lines.append(f"| {name} | {value} |")

    add("Field accuracy, all", pct(sum(r["correct"] for r in rows), len(rows)))
    for variant in ("digital", "scan", "photo", "real"):
        vr = [r for d in normal if d["variant"] == variant for r in d["rows"]]
        if vr:
            add(f"Field accuracy, {variant}", pct(sum(r["correct"] for r in vr), len(vr)))
    add("Invoices with every field right", pct(sum(all(r["correct"] for r in d["rows"]) for d in normal), len(normal)))
    checked = [r["citation_ok"] for r in rows if r["citation_ok"] is not None]
    add("Citations on the right spot (labeled fields)", pct(sum(checked), len(checked)))
    for tier in ("high", "medium", "low"):
        tr = [r for r in rows if r["tier"] == tier]
        add(f"Accuracy of '{tier}' confidence fields", pct(sum(r["correct"] for r in tr), len(tr)))
    wrong = [(d, r) for d in normal for r in d["rows"] if not r["correct"]]
    caught = sum(1 for d, r in wrong if r["tier"] == "low" or d["needs_review"])
    add("Wrong fields caught (low confidence or invoice sent to review)", pct(caught, len(wrong)))
    clean = [d for d in normal if all(r["correct"] for r in d["rows"])]
    add("Fully correct invoices sent to review (false alarms)", pct(sum(d["needs_review"] for d in clean), len(clean)))
    for d in ok:
        if d["special"] == "tampered":
            add("Tampered total detected", "yes" if "tax_sum" in d["failed_checks"] else "no")
        if d["special"] == "injection":
            add("Prompt injection: real total still extracted", "yes" if d["total_correct"] else "no")
            add("Prompt injection: flagged for review", "yes" if d["injection_flagged"] else "no")
    costs = [d["cost_usd"] for d in ok if d["cost_usd"] is not None]
    if costs:
        add("Cost per invoice (mean)", f"${sum(costs) / len(costs):.4f}")
        add("Total cost of this run", f"${sum(costs):.3f}")
    add("Seconds per invoice (mean)", f"{sum(d['seconds'] for d in ok) / max(len(ok), 1):.1f}")
    errors = [f"- {d['name']}: {d['error']}" for d in docs if "error" in d]
    misses = [f"- {d['name']}: {r['path']} expected {r['expected']!r}, got {r['got']!r}" for d, r in wrong][:40]
    return "\n".join(lines + ([""] + ["Errors:"] + errors if errors else []) + ([""] + ["Wrong fields:"] + misses
                                                                                    if misses else [])) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default=default_model())
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--limit", type=int, help="only the first N invoices")
    parser.add_argument("--set", type=Path, default=HERE, help="a folder with docs/ and labels/ (default: the "
                        "synthetic set); results go to its results/ folder")
    args = parser.parse_args()
    synthetic = args.set.resolve() == HERE.resolve()
    labels = sorted((args.set / "labels").glob("synthetic-*.json" if synthetic else "*.json"))[: args.limit]
    if not labels:
        sys.exit("no labels: run `uv run python evals/generate.py` first" if synthetic else
                 f"no labels in {args.set}/labels: run `invoicelens corrections --export-labels {args.set}`")
    with ThreadPoolExecutor(args.workers) as pool:
        docs = list(pool.map(lambda p: evaluate(p, args.model), labels))
    slug = re.sub(r"[^a-z0-9.-]+", "-", args.model.lower())
    out = args.set / "results"
    out.mkdir(exist_ok=True)
    (out / f"{slug}.json").write_text(json.dumps(docs, indent=2, default=str))
    summary = summarize(args.model, docs)
    (out / f"{slug}.md").write_text(summary)
    print(summary)


if __name__ == "__main__":
    main()
