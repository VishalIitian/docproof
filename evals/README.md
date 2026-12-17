# Evals

- `labels/<name>.json`: the correct `Invoice` for one document, written by hand. Committed.
- `docs/<name>.pdf` (or `.png` / `.jpg`): the document itself. **Not committed** (`.gitignore`).

Use synthetic invoices or public samples only. Never put real customer invoices here: they hold names, GSTINs and
amounts.

`labels/example.json` shows the format; delete it once you have real labels.

Run: `uv run python evals/run_eval.py`, then again with `--model claude-haiku-5-5` to compare.
