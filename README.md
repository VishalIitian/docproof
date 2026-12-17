# invoicelens

Extract invoice fields from PDFs, scans and photos with a vision model. Every value comes with the box on the page
it was read from, and arithmetic checks flag numbers that don't add up. Built for Indian GST invoices first.

> Status: early development. See the [roadmap](docs/ROADMAP.md).

| Milestone | Status |
|---|---|
| 0. Scaffold: ingest, CLI, CI | ✅ |
| 1. LLM extraction | ⬜ |
| 2. Grounding (citations) | ⬜ |
| 3. OCR for scans | ⬜ |
| 4. Checks and confidence | ⬜ |
| 5. Evals | ⬜ |
| 6. Demo | ⬜ |

## How it works

```mermaid
flowchart LR
    F[invoice] --> I[ingest] --> L[vision model] --> G[grounding] --> R[JSON + boxes + checks]
    I --> G
    L --> C[checks] --> R
```

The model reads the page and fills the schema; it never outputs coordinates. Grounding finds each value among the
words on the page and takes the box from there. Details: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Layout

```
src/invoicelens/
  models.py      data types shared by every stage (Page, Invoice, Citation, ExtractionResult)
  ingest.py      file -> page images + text-layer words
  ocr.py         words for scanned pages
  llm.py         page images -> Invoice (vision model)
  grounding.py   values -> boxes on the page
  checks.py      arithmetic and GST checks, confidence tiers
  pipeline.py    runs the stages in order
  cli.py         `invoicelens pages | extract | serve`
  server.py      FastAPI: POST /extract
evals/           labeled invoices and the scoring script
tests/           unit tests; test_grounding.py and test_checks.py are the specs for milestones 2 and 4
web/             demo page (milestone 6)
docs/            architecture and roadmap
```

## Setup

Requires [uv](https://docs.astral.sh/uv/) and Python 3.12+.

```bash
uv sync
ant auth login            # or: export ANTHROPIC_API_KEY=...
uv run invoicelens pages path/to/invoice.pdf
uv run pytest -q
```

Optional: `INVOICELENS_MODEL` picks the model (default `claude-opus-5-5`; `claude-haiku-5-5` is much cheaper, and
comparing the two is part of the evals).

## Credits

The idea of grounding every extracted value to a box on the page is inspired by
[ReadAnyDoc](https://github.com/arpitpatel25/ReadAnyDoc) (Apache-2.0). No code was copied from it. The initial
scaffold was generated with Claude Code.

## License

MIT
