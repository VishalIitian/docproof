"""Score the pipeline on hand-labeled invoices (milestone 5).

    uv run python evals/run_eval.py [--model claude-haiku-5-5]

Each evals/labels/<name>.json is the correct Invoice for evals/docs/<name>.pdf (or .png / .jpg).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from invoicelens import Invoice, extract
from invoicelens.ingest import SUPPORTED_SUFFIXES
from invoicelens.models import flatten

HERE = Path(__file__).parent


def score_field(expected: Any, got: Any) -> bool:
    """TODO (milestone 5): numbers equal within 0.01; text equal after casefolding and collapsing spaces;
    dates exactly equal. Decide what a missing value counts as, and write the rule down in evals/README.md."""
    raise NotImplementedError("Scoring is milestone 5 in docs/ROADMAP.md")


def find_document(name: str) -> Path | None:
    for suffix in sorted(SUPPORTED_SUFFIXES):
        path = HERE / "docs" / f"{name}{suffix}"
        if path.exists():
            return path
    return None


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model")
    args = parser.parse_args()

    right = total = 0
    for label in sorted((HERE / "labels").glob("*.json")):
        doc = find_document(label.stem)
        if doc is None:
            print(f"{label.stem}: no document in evals/docs/, skipped")
            continue
        expected = flatten(Invoice.model_validate(json.loads(label.read_text())))
        result = extract(doc, model=args.model)
        got = flatten(result.invoice)
        hits = sum(score_field(value, got.get(path)) for path, value in expected.items())
        right, total = right + hits, total + len(expected)
        print(f"{label.stem}: {hits}/{len(expected)} fields, {result.usage.input_tokens} in / "
              f"{result.usage.output_tokens} out tokens, {result.usage.seconds:.1f} s")
    if total:
        print(f"\noverall: {right}/{total} = {right / total:.1%}")


if __name__ == "__main__":
    main()
