# Architecture

invoicelens turns an invoice (PDF, scan or photo) into JSON. Every value comes with the box on the page it was
read from, plus arithmetic checks that say whether the numbers add up.

## Pipeline

```mermaid
flowchart LR
    F[invoice.pdf / .jpg] --> I[ingest<br/>page images + text-layer words]
    I -->|no text layer| O[ocr<br/>words from the image]
    I --> L[llm<br/>vision model fills the Invoice schema]
    O --> G
    I --> G[grounding<br/>find each value among the words]
    L --> G
    L --> C[checks<br/>line items, GST, totals]
    G --> S[confidence<br/>high / medium / low per field]
    C --> S
    S --> R[ExtractionResult JSON]
```

| Stage | File | Takes | Returns | Milestone |
|---|---|---|---|---|
| Ingest | `src/invoicelens/ingest.py` | a file path | `list[Page]`: one image per page, plus words with boxes when the PDF has a text layer | 0 (done) |
| LLM extraction | `src/invoicelens/llm.py` | `list[Page]` | `Invoice` + `Usage` | 1 |
| Grounding | `src/invoicelens/grounding.py` | `Invoice`, `list[Page]` | `dict[path, Citation]` | 2 |
| OCR | `src/invoicelens/ocr.py` | a `Page` with no words | `list[Word]` | 3 |
| Checks and confidence | `src/invoicelens/checks.py` | `Invoice`, citations | `list[CheckResult]`, `dict[path, Confidence]` | 4 |
| Orchestration | `src/invoicelens/pipeline.py` | a file path | `ExtractionResult` | done (glue) |
| CLI / API | `cli.py`, `server.py` | a file | JSON | done (glue) |

All the data types live in `src/invoicelens/models.py`.

## Design decisions

1. **The model returns values, never boxes.** Vision models are unreliable at pixel coordinates. The model reads the
   page and fills the schema; `grounding.py` then finds each value among the words on the page (from the PDF's text
   layer, or OCR for scans) and takes the box from there. A value that can't be found on the page is a warning sign.
2. **Boxes are normalized to the page.** `(0, 0)` is the top-left corner and `(1, 1)` the bottom-right, so a box
   doesn't depend on the DPI a page was rendered at. Multiply by the image size to draw it.
3. **Checks are code, not another model call.** "Do the line items add up to the subtotal?" has an exact answer.
   Code is free, instant and never makes things up.
4. **Confidence comes from evidence.** We don't ask the model how sure it is. A field is `high` when it was found on
   the page and every check covering it passed, `medium` when found but unchecked, and `low` when it wasn't found or a
   check failed.
5. **Nothing counts as better until the evals say so.** Every prompt change, model change or new stage gets measured
   on the labeled set in `evals/` before it becomes the default.

## Field paths

Citations, checks and confidence all refer to fields by path: `total`, `seller_gstin`, `line_items[2].amount`.
`models.flatten(invoice)` turns an `Invoice` into `{path: value}`, and every stage uses those same paths.

## Example result

```json
{
  "invoice": {"invoice_number": "INV-2041", "total": 1575.0, "...": "..."},
  "citations": {
    "total": {"path": "total", "text": "1,575.00",
              "bbox": {"page": 1, "x0": 0.81, "y0": 0.74, "x1": 0.92, "y1": 0.76}}
  },
  "checks": [{"name": "tax_sum", "passed": true, "fields": ["subtotal", "cgst", "sgst", "total"], "detail": ""}],
  "confidence": {"total": "high"},
  "usage": {"model": "claude-opus-5-5", "input_tokens": 3120, "output_tokens": 410, "seconds": 6.2},
  "warnings": []
}
```
