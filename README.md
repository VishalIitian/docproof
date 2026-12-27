# docproof

Ask questions about your documents (PDFs, scans, phone photos) and get answers where **every sentence is proven on
the page**. Each quote is looked for on the page and boxed, every number in an answer must be printed in its quote,
and anything that can't be proven is marked "not proven" instead of reading like the rest. Pull chosen fields out of
many documents into one table, each value proven the same way. Invoices and bank statements also get their
arithmetic checked (GST, GSTIN checksums, running balances), a review queue, and Excel and Tally export.

```
$ docproof extract lease.pdf
  → type detected (invoice, bank statement or other); title, summary and key facts, each proven on the page
$ docproof ask "How much notice does the tenant need to give?" --doc 1fd9d73fb4b4
  The tenant must give two months' notice to end the rent agreement.
      ✓ verified (S2 p1)
  Verified: every claim's quote is on the page, and its numbers are in the quote.
$ docproof fields extract rent_agreement --all  → rent, deposit, notice period... for every agreement, each value
                                                  verified or flagged; then `fields export` to Excel
$ docproof ask "How much did we pay Bluefin in March?"  → summed in code over the stored invoices
$ docproof serve                                → web page: upload, ask, see each quote boxed on the page
$ docproof mcp                                  → the same as tools for Claude Desktop / Claude Code
```

## Results

All test documents are made up and drawn by code, so every right answer is known ([details](evals/README.md)).

**Any document**: 14 documents (rent agreements, a 10-page lease, offer letters, insurance schedules, a loan
agreement, minutes, bank statements; 5 of them scans or photos) plus 3 invoices, with Claude Haiku 5.5
([report](evals/results/docs-claude-haiku-5-5.md)):

| | |
|---|---|
| Type detected | 17 of 17 |
| Right answers (46 questions) | 46 |
| ...with every claim also proven on the page | 43 |
| Quotes in answers that weren't on the page | 0 of 62 |
| "Not in the document" when it isn't (14 questions) | 14 |
| Questions across all 17 documents | 5 of 5 right, the right document found 5 of 5 |
| Custom field values: verified and right / verified but wrong (82 values) | 75 / **0** |
| Tampered bank statement | caught when read, and every answer about it says so |
| Cost of the whole run | $0.09 |

**Real scanned pages**: 50 random questions from DocVQA (old typewritten and faxed company documents, answers
written by people; [report](evals/results/docvqa-claude-haiku-5-5.md)). docproof got 42 right, 32 of them fully
proven; the same model looking at the page image the chat way got 49. Answering from OCR text alone, docproof got 34
right and marked 6 answers proven that weren't the answer, 2 of them OCR misreadings. Now the answer step sees the
scanned page too, and a number the OCR reads differently is sent to a person: 1 answer is marked proven without
being the answer, and that one leaves out words the question already gives. Its quotes were off the page 8 times in
59 (each one flagged), the chat way's 14 in 65.

**Invoices**: 30 GST invoices, 703 fields ([report](evals/results/claude-haiku-5-5.md)):

| | Claude Haiku 5.5 | Claude Opus 5.5 |
|---|---|---|
| Field accuracy | 99.7% | 100% |
| Values boxed on the right spot | 94% | 94% |
| Wrong values caught by checks or low confidence | 2 of 2 | (none wrong) |
| Tampered total / prompt injection flagged | ✅ / ✅ | ✅ / ✅ |
| Questions over all 30 (totals, rankings, lists, lookups) | 13 of 13 | |
| Cost per invoice | $0.0008 | $0.025 |

## Why not just paste it into ChatGPT?

For one short document, you can: the model reads it just as well. We ran the same model (Haiku 5.5) both ways on the
same pages and questions, asking the chat to quote the sentence behind its answer
([script](evals/doc_eval.py), [invoice version](evals/vs_chat.py)):

| | Chat | docproof |
|---|---|---|
| Right answers, one document at a time | 46 of 46 | 46 of 46 (43 fully proven) |
| Quotes that were really on the page | 71 of 71 | 62 of 62 |
| Is each quote and number checked? | no: a wrong quote looks like a right one | yes, in code; a failed claim says "not proven" |
| Tampered statement: warned in answers about it | 1 of 3 | 3 of 3 |
| Misread GSTINs on invoice photos noticed | 0 of 2 | 2 of 2 (checksum) |
| A question across many stored documents | paste them all in again | search finds the document (5 of 5) |
| A table of fields from many documents | copy by hand | `fields export`, each value proven |

So the difference isn't the model's reading. On these short, clean documents the chat quoted correctly every time.
The difference is that docproof doesn't ask you to trust it. It checks every quote and number, shows where each one
is on the page, and flags what it couldn't prove. It also does the things a chat can't: keep a library you can
search and query, compute totals in code, catch a statement whose balances don't add up before anyone asks, and turn
a pile of documents into rows you can export.

## What's inside

| Piece | What it does | Where |
|---|---|---|
| First read | page images (+ the PDF's text layer) → the type, a title, a summary and key facts, each with the quote that states it | `llm.py`, `pipeline.py` |
| Typed extraction | invoices and bank statements → strict JSON schemas; one retry on broken output | `llm.py`, `providers.py` |
| Quote checking | finds a quote among the page's words (fuzzy, in reading order), returns its boxes; checks a claim's numbers are in it | `quotes.py` |
| Grounding | finds each invoice or statement value on the page and takes its box from there; the model never outputs coordinates | `grounding.py` |
| OCR | Tesseract for scans and photos, after evening out the lighting and straightening the tilt | `ocr.py` |
| Checks | invoices: items and tax add up, CGST = SGST, GSTIN checksum; statements: opening + credits − debits = closing, every running balance, dates in order | `checks.py` |
| Guardrails | file-type sniffing, size and page limits, prompt-injection scan, sanity checks, PII masked in logs, review queue | `guardrails.py` |
| Answers | question → query plan → totals computed in code over invoices or bank transactions, or hybrid search (BM25 + embeddings) → an answer in claims, each with quotes, each checked | `rag.py` |
| Custom fields | your fields or a template (rent agreement, offer letter, insurance policy, loan agreement) → one value per field, each with its quote, verified or flagged | `fields.py` |
| Duplicates | the same invoice arriving again as a different file goes to review | `duplicates.py` |
| Corrections | a person fixes an invoice or statement value: re-checked, found on the page, recorded, approved again; approved invoices become eval labels | `corrections.py` |
| Storage | SQLite: documents, invoices, statements, field values, page images, a full-text index and embeddings. Optionally the search index in PostgreSQL with pgvector | `store.py`, `pgstore.py` |
| Export | Excel and CSV (invoices, line items, statements, transactions, field tables), Tally XML | `export.py`, `fields.py` |
| Web + API | FastAPI with an optional API key; one page to upload, ask, extract fields, review and export | `server.py`, `static/` |
| MCP server | `extract_document`, `ask_documents`, `extract_fields`, `list_field_templates`, `search_documents`, `list_documents`, `review_queue` | `mcp_server.py` |
| Evals | made-up documents with known answers; scorers for reading, answers, fields and the chat-app comparison | `evals/` |

How the pieces fit, and why each design choice was made: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

Everything in one place (features, the chat comparison, every eval, design decisions, resume bullets and interview
questions): [docs/GUIDE.md](docs/GUIDE.md).

## Setup

Requires [uv](https://docs.astral.sh/uv/), Python 3.12+, and Tesseract for scans and photos
(`brew install tesseract` or `sudo apt install tesseract-ocr`).

```bash
git clone https://github.com/VishalIitian/docproof && cd docproof
uv sync
```

Then one of these for the model:

```bash
export FASTROUTER_API_KEY=...   # FastRouter (OpenAI-compatible gateway): reading + embeddings
# or
ant auth login                  # Anthropic directly (or export ANTHROPIC_API_KEY=...): reading; search is keyword-only
```

Keep keys in your shell or a `.env` you load yourself; never commit them.

```bash
uv run docproof extract agreement.pdf                # detects the type and stores it; --type to say it, --no-store to skip
uv run docproof extract statement.jpg --type bank_statement
uv run docproof ask "When can the tenant leave?" --doc <document-id>   # repeat --doc for several; none for all
uv run docproof ask "How much went to rent this year?" --strict        # leave out claims that weren't proven
uv run docproof fields templates
uv run docproof fields extract rent_agreement --all  # or name document ids
uv run docproof fields extract --field "rent:money:monthly rent" --field "lock_in:text:lock-in period" <id> <id>
uv run docproof fields export rent_agreement --out agreements.xlsx
uv run docproof list --type other                    # or invoice, bank_statement
uv run docproof review
uv run docproof correct <document-id> total=1575 seller_gstin=27AAPFU0939F1ZV --note "checked the PDF"
uv run docproof approve <document-id>                # or --reject
uv run docproof export --format xlsx --out invoices.xlsx   # or csv, csv-items, xlsx-statements, csv-transactions, tally
uv run docproof serve                                # http://127.0.0.1:8000
uv run pytest -q                                     # 146 tests (6 need PostgreSQL), no key needed
```

### How an answer is proven

The model answers in claims, one fact each, and for each fact gives the source and the exact words that state it.
Then code checks every claim:

- **verified**: each quote was found on the page (fuzzy score ≥ 90, so spacing and punctuation don't matter), and
  every number in the claim is printed in its quotes;
- **computed**: the figures came from code (sums, counts, the largest payment), not from the model;
- **extracted**: quoted from an invoice's or statement's fields, which were themselves found on the page and checked;
- **weak**: the quote is only roughly on the page, or it was read off a scan and the OCR text reads one of its
  numbers differently ("the page text (OCR) reads 1044 here, not 1944: check the scan");
- **not proven**: a quote isn't on the page, or the claim has a number its quotes don't (a year printed on the quoted
  page is allowed: "the closing balance for April 2026").

Scans and photos go to the answer step as images too (up to 4 pages), because OCR misreads old pages and the model
reads the image better. The quotes are still checked against the OCR words.

The web page shows each claim with its status; click its source and the page opens with the quote boxed. `--strict`
(or "proven only") leaves unproven claims out. The model is told never to do arithmetic: totals over invoices or bank
transactions are computed in code and handed to it.

### Review, corrections and the feedback loop

A document goes to review when a check fails (an invoice's tax doesn't add up, a statement's running balance
breaks), a value can't be found on the page, most of its key facts can't be found (a poor scan), the page holds
text aimed at the AI, or it may be a **duplicate** invoice: an earlier one from the same seller with the same
number, or the same date and total. Answers built on a document waiting for review say so.

On the web page, open it, click **Correct values**, fix what's wrong, **Save**, then **Approve**. Each correction is
checked and looked for on the page, every check runs again, it's recorded with the old value, the new value, the
time and your note, and the document goes back to review until someone approves it.

The corrections are also the most useful data the project collects: each one is a measured model error.
`docproof corrections` shows which fields get fixed most, and `docproof corrections --export-labels evals/real` turns
approved invoices into an eval set. `evals/real/` is gitignored: it holds real documents.

### Getting the data out

- **Field tables** (`fields export`): one row per document, one column per field, and an Evidence sheet with each
  value's quote, page and status. Values that need checking are listed per row.
- **Excel** (`--format xlsx`): Invoices and Line items sheets, real dates and numbers. `xlsx-statements`: Statements
  and Transactions sheets. Also `csv`, `csv-items`, `csv-transactions`. Rejected documents are left out.
- **Tally** (Tally Prime XML import): `--format tally-ledgers` (a ledger per supplier), then `--format tally` (a
  purchase voucher per invoice). Only invoices that passed their checks or that you approved, and only if they
  balance. These follow Tally's import format but haven't been imported into a real Tally yet: **try them in a test
  company first.**

### Use it from Claude (MCP)

```bash
claude mcp add docproof -e FASTROUTER_API_KEY=$FASTROUTER_API_KEY \
  -- uv --directory "$PWD" run docproof mcp
```

Then ask Claude things like "read ~/Downloads/lease.pdf and tell me the lock-in period and the notice period".
`ask_documents` returns each claim with its status, so Claude can tell you what was proven.

### Search index in PostgreSQL

SQLite compares a question with every chunk, which is exact but slows down as documents are added. With
`DOCPROOF_PG_URL` set, the chunks go to PostgreSQL instead, with a pgvector HNSW index. On 20,000 made-up vectors
(GitHub's runner, 1,536 dimensions, top 10) the median search took 1.8 ms against 160 ms, and found the same
neighbours; made-up vectors are easier than real text, so expect it to miss a few there
([pgvector_bench.py](evals/pgvector_bench.py)). The whole test suite runs on both in CI. Chunks already in SQLite are
not copied over: read the documents again.

### Settings

| Variable | Default | |
|---|---|---|
| `DOCPROOF_MODEL` | `claude-opus-5-5` | `claude-haiku-5-5` is 30× cheaper and nearly as accurate here |
| `DOCPROOF_PROVIDER` | `fastrouter` if its key is set, else `anthropic` | |
| `DOCPROOF_EMBEDDING_MODEL` | `openai/text-embedding-3-small` | FastRouter only |
| `DOCPROOF_DATA_DIR` | `~/.docproof` | the database and page images |
| `DOCPROOF_PG_URL` | unset | `postgresql://…`: keep the search index in PostgreSQL with pgvector (`uv sync --extra postgres`) |
| `DOCPROOF_API_KEY` | unset | when set, every `/api` call needs `Authorization: Bearer <key>` |
| `DOCPROOF_MAX_FILE_MB` / `DOCPROOF_MAX_PAGES` | 20 / 10 | |

The server listens on 127.0.0.1 only. Before putting it anywhere else, set `DOCPROOF_API_KEY` and put it behind
HTTPS.

## Layout

```
src/docproof/
  models.py        data types shared by every stage
  ingest.py        file → page images + text-layer words
  ocr.py           words for scans and photos (cleanup, deskew, Tesseract)
  providers.py     model clients: FastRouter, Anthropic, and a fake for tests
  llm.py           the prompts and schemas: first read, invoice, bank statement
  quotes.py        finding quotes on the page; checking a claim's numbers
  grounding.py     invoice and statement values → boxes on the page
  checks.py        invoice and statement checks, confidence tiers
  guardrails.py    input limits, injection scan, sanity checks, PII masking, review reasons
  pipeline.py      runs the stages in order
  store.py         SQLite: documents, invoices, statements, field values, chunks, full-text and vector search
  pgstore.py       the same search index in PostgreSQL: pgvector HNSW and full text (optional)
  rag.py           query planning, totals in code, hybrid retrieval, answers in checked claims
  fields.py        custom fields and templates, verified values, field tables
  service.py       read + store + index, with de-duplication
  duplicates.py    the same invoice arriving as a different file
  corrections.py   human fixes: re-check, audit trail, feedback stats, eval labels
  export.py        Excel, CSV and Tally XML
  server.py        FastAPI
  static/          the web page
  mcp_server.py    MCP tools
  cli.py           the `docproof` command
evals/             generate.py and generate_docs.py (made-up test documents), run_eval.py (invoice extraction),
                   rag_eval.py (invoice questions), doc_eval.py (any document), vs_chat.py, labels/, results/
tests/             unit and end-to-end tests with a fake model
```

## Limits

- On real old scans (DocVQA) it gets fewer right than the model looking at the image (42 vs 49 of 50), and 10 of its
  42 aren't proven, mostly because the OCR text doesn't contain what the image shows, so the quote can't be found.
  Measure on your own documents before relying on it.
- The number check proves a claim's numbers are printed in its quote, not that each is attributed right: a claim
  that swapped two numbers from the same quoted line would pass. Quotes are kept to the line that states the fact.
- Key facts and answers about documents other than invoices and statements have no arithmetic to check: they are
  proven by their quotes alone.
- Single-user: there are no accounts or per-user document access. Anyone with the API key sees every document.
- Phone photos: OCR can misread characters ("1,60.000"), and then the claim is flagged rather than proven.
- Corrections work on invoices and bank statements, and can't add or remove rows.
- The Tally export hasn't been imported into a real Tally yet.

## Credits

Built with Claude Code as a pair programmer.

## License

MIT
