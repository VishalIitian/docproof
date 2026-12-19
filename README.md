# invoicelens

Read Indian GST invoices (PDFs, scans, phone photos) with a vision model, and **don't trust the answer blindly**:
every value is found on the page and boxed, the arithmetic and GSTINs are checked, uncertain invoices and possible
duplicates go to a review queue where a person corrects and approves them, and you can ask questions across all of
them with cited, computed-in-code answers. Every correction is recorded and becomes eval data.

```
$ invoicelens extract invoice.pdf          → JSON, with a source box and a confidence level for every value
$ invoicelens ask "How much did we pay Bluefin in March?"
  We paid INR 1,23,726.00 across 1 invoice [S1] ...
$ invoicelens serve                         → web page: upload, see the boxes, review, ask
$ invoicelens mcp                           → the same as tools for Claude Desktop / Claude Code
```

**Results** on 30 synthetic invoices, 703 fields ([details](evals/README.md)):

| | Claude Haiku 5.5 | Claude Opus 5.5 |
|---|---|---|
| Field accuracy | 99.7% | 100% |
| Citations on the right spot | 94% | 94% |
| Wrong values caught by checks or low confidence | 2 of 2 | (none wrong) |
| Tampered total / prompt injection flagged | ✅ / ✅ | ✅ / ✅ |
| Cost per invoice | $0.0008 | $0.025 |

Question answering, 13 questions over the same invoices (totals, rankings, averages, item lists, lookups, questions
with no answer): **13 of 13** right with Haiku 5.5, about a cent in all ([details](evals/results/rag-claude-haiku-5-5.md)).

## Why not just paste invoices into ChatGPT?

For a few invoices, you can: the model reads them just as well. We measured the same model (Haiku 5.5) both ways on
the 30 dummy invoices: upload each with a plain request and keep the replies, versus invoicelens
([script](evals/vs_chat.py), [full results](evals/results/vs-chat-claude-haiku-5-5.md)).

| | Chat, replies saved | invoicelens |
|---|---|---|
| Questions across all 30 invoices (sums, counts, top supplier) | 5 of 5 | 5 of 5 |
| Prompt injection ignored and pointed out | yes | yes |
| Tampered total noticed | in 1 of 2 runs | every run (a check in code) |
| Misread GSTINs noticed | 0 of 2 | 2 of 2 (checksum) |
| Grand total shown on the page | 11 of 28 (model asked for a box) | 24 of 28 |
| Saved data | prose, dates in 3 formats | database rows: ISO dates, numbers |
| Cost of the run | $0.050 | $0.030 |

So the difference isn't reading. It's the things a model can't do for itself: notice its own misreads, behave the
same way every time, show where each value came from, and turn a pile of bills into data you can query and export
without copying anything by hand. The gap grows with volume; at 30 invoices the chat way still works.

## What's inside

| Piece | What it does | Where |
|---|---|---|
| Vision extraction | page images (+ the PDF's text layer) → a strict JSON schema; one retry on broken output | `llm.py`, `providers.py` |
| Grounding (citations) | finds each value among the page's words and takes its box from there; the model never outputs coordinates | `grounding.py` |
| OCR | Tesseract for scans and photos, after evening out lighting and straightening the tilt | `ocr.py` |
| Checks + confidence | line items add up, tax adds up, CGST = SGST, GSTIN checksum; high / medium / low per field | `checks.py` |
| Guardrails | file-type sniffing and size/page limits, prompt-injection scan, sanity checks, PII masked in logs, review queue | `guardrails.py` |
| Duplicates | the same bill arriving again as a different file (same seller + invoice number, or same seller + date + total) goes to review | `duplicates.py` |
| Corrections | a person fixes a value: re-checked, found on the page, recorded in an audit trail, approved again; approved invoices become eval labels | `corrections.py` |
| Storage | SQLite: invoices, line items, page images, a full-text index and embeddings | `store.py` |
| RAG | question → query plan → SQL for totals, averages, per-supplier/month breakdowns and item questions (computed in code) or hybrid search (BM25 + embeddings, rank fusion) → cited answer | `rag.py` |
| Export | Excel (invoices + line items), CSV, and Tally XML (supplier ledgers and purchase vouchers) | `export.py` |
| Web + API | FastAPI with optional API key; a single-page UI with boxes, review buttons, export and an ask box | `server.py`, `static/` |
| MCP server | `extract_invoice`, `ask_invoices`, `search_invoices`, `list_invoices`, `review_queue` | `mcp_server.py` |
| Evals | synthetic invoices with known answers; scorers for extraction and for question answering; a chat-app comparison | `evals/` |

How the pieces fit, and why each design choice was made: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

Everything in one place (features, the ChatGPT comparison, every eval, design decisions, resume bullets and
interview questions): [docs/GUIDE.md](docs/GUIDE.md).

## Setup

Requires [uv](https://docs.astral.sh/uv/), Python 3.12+, and Tesseract for scans and photos
(`brew install tesseract` or `sudo apt install tesseract-ocr`).

```bash
git clone https://github.com/VishalIitian/invoicelens && cd invoicelens
uv sync
```

Then one of these for the model:

```bash
export FASTROUTER_API_KEY=...   # FastRouter (OpenAI-compatible gateway): extraction + embeddings
# or
ant auth login                  # Anthropic directly (or export ANTHROPIC_API_KEY=...): extraction; search is keyword-only
```

Keep keys in your shell or a `.env` you load yourself; never commit them.

```bash
uv run invoicelens extract path/to/invoice.pdf          # stores it too; --no-store to skip
uv run invoicelens extract scan.jpg --model claude-haiku-5-5
uv run invoicelens ask "Which invoices included office chairs?"
uv run invoicelens list
uv run invoicelens review
uv run invoicelens correct <document-id> total=1575 seller_gstin=27AAPFU0939F1ZV --note "checked the PDF"
uv run invoicelens approve <document-id>                  # or --reject
uv run invoicelens corrections                            # what people fixed, and how often the model was right
uv run invoicelens export --format xlsx --out invoices.xlsx   # or csv, csv-items, tally, tally-ledgers
uv run invoicelens serve                                # http://127.0.0.1:8000
uv run pytest -q                                        # 105 tests, no network or key needed
```

### Review, corrections and the feedback loop

An invoice goes to review when a check fails, a value can't be found on the page, the page holds text aimed at the AI,
or it may be a **duplicate**: an earlier invoice from the same seller with the same number, or the same date and total
(caught even when the copy is a different file, like a photo of a PDF you already have).

On the web page, open it, click **Correct values**, fix what's wrong, **Save**, then **Approve**. Each correction:

- is checked (numbers must be numbers, dates YYYY-MM-DD) and looked for on the page, and every check runs again
- is recorded with the old value, the new value, the time and your note (`GET /api/documents/{id}/corrections`)
- puts the invoice back in review until someone approves it, even if it was approved before
- updates the search index, the answers and the exports

The corrections are also the most useful data the project collects: each one is a measured model error.
`invoicelens corrections` shows which fields get fixed most and how often the model was right on the invoices people
approved, and `invoicelens corrections --export-labels evals/real` turns approved invoices into an eval set
(`uv run python evals/run_eval.py --set evals/real`). That's how the evals move from synthetic invoices to your own,
without labeling anything by hand. `evals/real/` is gitignored: it holds real documents.

### Getting the data out

- **Excel** (`--format xlsx`): an Invoices sheet and a Line items sheet, real dates and numbers, one row per
  invoice with its review status. Rejected invoices are left out. Also `csv` and `csv-items`.
- **Tally** (Tally Prime, XML import via Gateway of Tally → Import): first `--format tally-ledgers` (a ledger per
  supplier, under Sundry Creditors), then `--format tally` (a purchase voucher per invoice: the supplier is credited
  the total against the bill number; purchase, input CGST/SGST/IGST and any round-off are debited). Only invoices
  that passed their checks or that you approved are included, and only if they balance; skipped ones are listed.
  Your company needs ledgers named Purchase, Input CGST, Input SGST, Input IGST and Round Off, or name yours:
  `--ledger purchase="Purchase @ 18%" --ledger igst="IGST Input"`.

The Tally files follow Tally's XML import format but haven't been imported into a real Tally yet: **try them in a test
company first.** Every export is also on the web page and at `GET /api/export?format=...`.

### Use it from Claude (MCP)

```bash
claude mcp add invoicelens -e FASTROUTER_API_KEY=$FASTROUTER_API_KEY \
  -- uv --directory "$PWD" run invoicelens mcp
```

Then ask Claude things like "extract ~/Downloads/invoice.pdf and tell me if anything looks off".

### Settings

| Variable | Default | |
|---|---|---|
| `INVOICELENS_MODEL` | `claude-opus-5-5` | `claude-haiku-5-5` is 30× cheaper and nearly as accurate here |
| `INVOICELENS_PROVIDER` | `fastrouter` if its key is set, else `anthropic` | |
| `INVOICELENS_EMBEDDING_MODEL` | `openai/text-embedding-3-small` | FastRouter only |
| `INVOICELENS_DATA_DIR` | `~/.invoicelens` | the database and page images |
| `INVOICELENS_API_KEY` | unset | when set, every `/api` call needs `Authorization: Bearer <key>` |
| `INVOICELENS_MAX_FILE_MB` / `INVOICELENS_MAX_PAGES` | 20 / 10 | |

The server listens on 127.0.0.1 only. Before putting it anywhere else, set `INVOICELENS_API_KEY` and put it behind
HTTPS.

## Layout

```
src/invoicelens/
  models.py        data types shared by every stage
  ingest.py        file → page images + text-layer words
  ocr.py           words for scans and photos (cleanup, deskew, Tesseract)
  providers.py     model clients: FastRouter, Anthropic, and a fake for tests
  llm.py           the extraction prompt and schema
  grounding.py     values → boxes on the page
  checks.py        arithmetic and GST checks, confidence tiers
  guardrails.py    input limits, injection scan, sanity checks, PII masking, review reasons
  pipeline.py      runs the stages in order
  store.py         SQLite: documents, invoices, chunks, full-text and vector search
  rag.py           query planning, hybrid retrieval, cited answers
  service.py       extract + store + index, with de-duplication
  duplicates.py    the same invoice arriving as a different file
  corrections.py   human fixes: re-check, audit trail, feedback stats, eval labels
  export.py        Excel, CSV and Tally XML
  server.py        FastAPI
  static/          the web page
  mcp_server.py    MCP tools
  cli.py           the `invoicelens` command
evals/             generate.py (synthetic invoices), run_eval.py (extraction), rag_eval.py (questions),
                   vs_chat.py (vs a chat app), labels/, results/
tests/             unit and end-to-end tests with a fake model
```

## Limits

- Tested on synthetic invoices from two layouts. Real invoices (handwriting, stamps, wrapped tables, many pages) will
  be harder; measure on real ones you're allowed to use before relying on it.
- Single-user: there are no accounts or per-user document access. Anyone with the API key sees every invoice.
- Phone photos: OCR still misses about a third of the values on hard photos, so those invoices often go to review
  even when the model read them right.
- Corrections change values but can't add or remove line items.
- The duplicate check matches sellers by GSTIN or name: a copy where both were misread would slip through.
- The Tally export hasn't been imported into a real Tally yet, and it books each invoice to one purchase ledger
  (no per-item stock entries or per-rate ledgers).

## Credits

The idea of grounding every extracted value to a box on the page is inspired by
[ReadAnyDoc](https://github.com/arpitpatel25/ReadAnyDoc) (Apache-2.0). No code was copied from it. Built with the
help of Claude Code.

## License

MIT
