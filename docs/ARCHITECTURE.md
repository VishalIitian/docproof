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
    P -->|aggregate / list| SQL[SQL over invoices<br/>sums computed in code]
    P -->|search| H[hybrid search<br/>BM25 + embeddings, RRF]
    H --> D[diversify<br/>one chunk per invoice first]
    D --> W[+ each invoice's summary]
    SQL --> A[answer<br/>LLM, cites S1, S2…]
    W --> A
    A --> V[keep only citations<br/>that were given]
```

Each stored invoice becomes chunks: one **summary** (the extracted fields as a sentence) and **page chunks** (12 lines
of page text each, with their box, prefixed with which invoice they came from).

## Design decisions

1. **The model returns values, never boxes.** Vision models are unreliable at pixel coordinates. The model fills the
   schema; grounding finds each value among the words on the page and takes the box from there. A value that can't
   be found is a warning sign, not something to hide.
2. **Checks are code, not another model call.** "Do the line items add up?" has an exact answer. So does a GSTIN's
   check character: in the evals it caught both digits the model misread on phone photos.
3. **Confidence comes from evidence.** We don't ask the model how sure it is. `high`: found on the page and every
   check covering it passed. `medium`: found, but no check covers it. `low`: not found, or a check failed.
4. **When we can't verify, we say so.** Anything low-confidence, any failed check, any injection-looking text sends
   the invoice to the review queue. Answers that rely on unreviewed invoices say so; rejected invoices are left out.
5. **Numbers in answers are computed, not generated.** For "how much did we pay X", the plan becomes a parameterized
   SQL query and the sums are done in Python; the model only phrases the result. Models are bad at adding 14 numbers.
6. **The document is data.** The system prompt says so, injection-looking lines are flagged, and the model's output
   is constrained to the schema, so a hostile invoice can at worst get a wrong value, which the checks then catch.
7. **Boxes are normalized** (0–1, origin top-left), so they don't depend on render DPI.
8. **Nothing counts as better until the evals say so.** Every OCR setting in `ocr.py` was chosen by measuring how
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
