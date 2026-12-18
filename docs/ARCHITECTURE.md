# Architecture

invoicelens has two halves. **Extraction** turns one invoice into checked, cited JSON. **Questions** (RAG) answer
across every stored invoice. Guardrails run through both.

## Extraction

```mermaid
flowchart LR
    F[file] --> GI[guardrails<br/>type, size, pages]
    GI --> I[ingest<br/>page images + text-layer words]
    I -->|no text layer| O[ocr<br/>clean up, deskew, Tesseract]
    I --> J[injection scan]
    I --> L[llm<br/>vision model → Invoice schema]
    O --> G
    I --> G[grounding<br/>find each value on the page]
    L --> G
    L --> C[checks<br/>sums, GST split, GSTIN checksum]
    G --> S[confidence<br/>high / medium / low]
    C --> S
    J --> R
    S --> R[review reasons<br/>→ review queue]
    R --> DB[(store + index)]
```

| Stage | File | Takes → returns |
|---|---|---|
| Input guardrails | `guardrails.py` | path → raises `InputRejected` (bytes don't match the extension, too big, too many pages) |
| Ingest | `ingest.py` | path → `list[Page]`: an image per page, plus words with boxes from the PDF text layer |
| OCR | `ocr.py` | page without words → `list[Word]` |
| Injection scan | `guardrails.py` | pages → lines that look like instructions to an AI |
| Extraction | `llm.py`, `providers.py` | pages → `Invoice` + `Usage` (tokens, cost, seconds) |
| Grounding | `grounding.py` | `Invoice` + pages → `{path: Citation}` |
| Checks | `checks.py` | `Invoice` → `list[CheckResult]`; + citations → `{path: confidence}` |
| Review | `guardrails.py` | result → reasons; any reason means `needs_review` |
| Pipeline | `pipeline.py` | path → `ExtractionResult` |
| Service | `service.py` | path → stored, indexed `ExtractionResult` (same file twice = no second model call) |

## Questions (RAG)

```mermaid
flowchart LR
    Q[question] --> P[plan<br/>LLM → intent, seller, dates]
    P -->|aggregate / list| SQL[SQL over invoices<br/>+ item filter on line items<br/>sums computed in code]
    P -->|search| H[hybrid search<br/>BM25 + embeddings, RRF]
    H --> D[diversify<br/>one chunk per invoice first]
    D --> W[+ each invoice's summary]
    SQL --> A[answer<br/>LLM, cites S1, S2…]
    W --> A
    A --> V[keep only citations<br/>that were given]
```

Each stored invoice becomes chunks: one **summary** (the extracted fields as a sentence) and **page chunks** (12 lines
of page text each, with their box, prefixed with which invoice they came from).

## Review and feedback

```mermaid
flowchart LR
    E[extraction<br/>+ checks] --> DUP[duplicate check<br/>against earlier invoices]
    DUP -->|all clear| OK[checks passed]
    DUP -->|any reason| R[review queue]
    R --> C[person corrects<br/>re-checked, re-found on page,<br/>audit trail, re-indexed]
    C --> R
    R --> AP[approved] --> X[exports, Tally]
    OK --> X
    AP --> L[eval labels<br/>corrections --export-labels]
    L --> EV[run_eval.py --set]
```

| Stage | Module | In → out |
|---|---|---|
| Duplicates | `duplicates.py` | invoice + store → earlier, non-rejected invoices from the same seller with the same number, or the same date and total |
| Corrections | `corrections.py` | document + `{path: value}` → re-checked result, status `pending`, rows in `corrections` |
| Feedback | `corrections.py` | store → corrections per field, field accuracy on approved invoices, an eval set |

Pages are stored with their words and the original file, so a correction can be found on the page and an approved
invoice can be re-extracted by the evals.

## Design decisions

1. **The model returns values, never boxes.** Asked directly where the grand total is, Haiku 5.5 put its box on the
   right spot for 11 of 28 invoices; grounding got 24 (`evals/vs_chat.py`). The model fills the schema; grounding
   finds each value among the words on the page and takes the box from there. A value that can't be found is a
   warning sign, not something to hide.
2. **Checks are code, not another model call.** "Do the line items add up?" has an exact answer, every time. Asked
   plainly to extract a tampered invoice, the same model pointed out the wrong total in one run and missed it in the
   next. A GSTIN's check character is also exact: it caught both digits the model misread on phone photos, which the
   model, having misread them, had no way to notice.
3. **Confidence comes from evidence.** We don't ask the model how sure it is. `high`: found on the page and every
   check covering it passed. `medium`: found, but no check covers it. `low`: not found, or a check failed.
4. **When we can't verify, we say so.** Anything low-confidence, any failed check, any injection-looking text sends
   the invoice to the review queue. Answers that rely on unreviewed invoices say so; rejected invoices are left out.
5. **Numbers in answers are computed, not generated.** For "how much did we pay X" or "which supplier is biggest",
   the plan becomes a parameterized SQL query and the sums are done in Python; the model only phrases the result.
   Current models add up 30 totals correctly too (measured), but code stays exact at 3,000 invoices, and sending one
   computed number is cheaper than pasting every invoice into the prompt.
6. **The document is data.** The system prompt says so, injection-looking lines are flagged, and the model's output
   is constrained to the schema, so a hostile invoice can at worst get a wrong value, which the checks then catch.
7. **Boxes are normalized** (0–1, origin top-left), so they don't depend on render DPI.
8. **Exports are stricter the closer they get to the books.** Excel and CSV include invoices still waiting for review,
   marked as such: a spreadsheet is where people check things. Tally only takes invoices that passed their checks or
   that a person approved, and only if they balance; a wrong entry in the accounts costs far more to undo. Text from
   documents never becomes a spreadsheet formula (`=HYPERLINK(...)` in a seller name stays text), and the XML is
   built with an XML library, so names with `&` or `<` can't break the file.
9. **People's corrections are data, not just fixes.** Each one is recorded (old value, new value, time, note) and
   never edited. A changed invoice needs approving again, even if it was approved before, because the approval was
   for different values. Approved invoices become eval labels, which is the cheapest way to get real ones.
10. **Nothing counts as better until the evals say so.** Every OCR setting in `ocr.py` was chosen by measuring how
   many true values could be found on the eval scans.

## Field paths

Citations, checks and confidence refer to fields by path: `total`, `seller_gstin`, `line_items[2].amount`.
`models.flatten(invoice)` turns an `Invoice` into `{path: value}`, and every stage uses the same paths.

## Example result

```json
{
  "document_id": "233aaf1c2c0a",
  "invoice": {"invoice_number": "745/03/26", "total": 27305.25, "...": "..."},
  "citations": {
    "total": {"path": "total", "text": "27,305.25",
              "bbox": {"page": 1, "x0": 0.85, "y0": 0.381, "x1": 0.932, "y1": 0.395}}
  },
  "checks": [{"name": "tax_sum", "passed": true, "fields": ["subtotal", "igst", "total"], "detail": ""}],
  "confidence": {"total": "high"},
  "needs_review": false,
  "review_reasons": [],
  "injection_flags": [],
  "usage": {"model": "anthropic/claude-opus-5.5", "calls": 1, "cost_usd": 0.0259, "seconds": 5.1},
  "warnings": []
}
```
