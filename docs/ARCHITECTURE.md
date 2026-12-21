# Architecture

docproof has three parts. **Reading** turns one document into checked, cited data: its type, a title, a summary and
key facts for any document, and typed fields for invoices and bank statements. **Questions** answer across every
stored document (or chosen ones), in claims that code checks against the pages. **Fields** pull chosen values out of
many documents into a table, each one checked the same way. Guardrails and the review queue run through all three.

## Reading

```mermaid
flowchart LR
    F[file] --> GI[guardrails<br/>type, size, pages]
    GI --> I[ingest<br/>page images + text-layer words]
    I -->|no text layer| O[ocr<br/>clean up, deskew, Tesseract]
    I --> J[injection scan]
    I --> OV[first read<br/>type, title, summary,<br/>key facts with quotes]
    OV -->|invoice| L[invoice schema]
    OV -->|bank statement| ST[statement schema]
    OV -->|anything else| KF[key facts]
    O --> Q
    KF --> Q[quotes<br/>find each quote on the page]
    L --> G[grounding<br/>find each value on the page]
    ST --> G
    L --> C[checks<br/>sums, GST split, GSTIN /<br/>balances, running balance]
    ST --> C
    G --> S[confidence<br/>high / medium / low]
    C --> S
    Q --> S
    J --> R
    S --> R[review reasons<br/>→ review queue]
    R --> DB[(store + index)]
```

One general call reads every document first. Invoices and bank statements, which have arithmetic to check, then get
a second call with a strict schema of their own. Naming the type (`--type`, `?doc_type=`) skips the first read for
those two.

| Stage | File | Takes → returns |
|---|---|---|
| Input guardrails | `guardrails.py` | path → raises `InputRejected` (bytes don't match the extension, too big, too many pages) |
| Ingest | `ingest.py` | path → `list[Page]`: an image per page, plus words with boxes from the PDF text layer |
| OCR | `ocr.py` | page without words → `list[Word]`, each with its line height on the straightened page |
| Injection scan | `guardrails.py` | pages → lines that look like instructions to an AI |
| First read | `llm.py` | pages → `Overview`: type, title, summary, key facts (label, value, quote, page) |
| Typed extraction | `llm.py`, `providers.py` | pages → `Invoice` or `BankStatement` + `Usage` (tokens, cost, seconds) |
| Quotes | `quotes.py` | key facts + pages → a box and a confidence for each fact |
| Grounding | `grounding.py` | `Invoice` / `BankStatement` + pages → `{path: Citation}` |
| Checks | `checks.py` | typed data → `list[CheckResult]`; + citations → `{path: confidence}` |
| Review | `guardrails.py` | result → reasons; any reason means `needs_review` |
| Pipeline | `pipeline.py` | path → `ExtractionResult` |
| Service | `service.py` | path → stored, indexed `ExtractionResult` (same file twice = no second model call) |

## Questions

```mermaid
flowchart LR
    Q[question] --> P[plan<br/>LLM → intent, filters,<br/>invoices or bank transactions]
    P -->|aggregate / list| SQL[SQL over invoices or<br/>bank transactions<br/>sums computed in code]
    P -->|search| H[hybrid search<br/>BM25 + embeddings, RRF]
    Q -->|chosen agreements, letters...| W2[read them whole<br/>if under 40k characters]
    H --> D[+ summaries; + a short document's<br/>pages when only its summary was found]
    SQL --> A[answer<br/>claims, each with quotes<br/>+ scanned pages as images]
    D --> A
    W2 --> A
    A --> V[verify each claim<br/>quote on the page?<br/>numbers in the quote?]
```

Each stored document becomes chunks: one **summary** (an invoice's or statement's fields as sentences, or another
document's title, summary and proven key facts) and **page chunks** (12 lines of page text each, with their box,
prefixed with which document they came from).

**Answers are claims.** The model answers in a list of claims, one fact each; each fact cites a source and the exact
words in it. Code then checks every claim (`rag.Verifier`):

| Status | Means |
|---|---|
| verified | every quote was found on its page (`quotes.QuoteFinder`, fuzzy ≥ 90) and every number in the claim is printed in its quotes |
| computed | its figures are the ones code computed for this question (sums, counts, the largest payment) |
| extracted | quoted from an invoice's or statement's summary, which is built from fields that were found on the page and checked |
| weak | a quote is only roughly on the page (75–90), or the model read a number off a scan that the OCR text reads differently ("1944" where OCR has "1044"): a person checks the scan |
| not proven | a quote isn't on the page, there's no quote, the claim has a number its quotes don't, or its quote misstates a number on a page with a text layer |
| note | a caveat: what's missing, or that a document is waiting for review; notes may not carry numbers |

A quote is found by aligning it with the page's words in reading order (`rapidfuzz` partial alignment over
normalized text), then mapping the match back to the words, which gives one box per printed line. A year printed on
the quoted page may appear in a claim without being in its quote ("the closing balance for April 2026"); every
other number must be in the quote.

**Scans and photos are read twice.** Their page text comes from OCR, which misreads old typewritten and faxed
pages. So for a search question, up to 4 scanned pages go to the answer step as images next to their text
(`rag.scanned_pages`), and the model quotes what the image shows. Code still looks for the quote among the OCR words.
If a quote matches closely but one of its numbers isn't in the matched OCR text (`quotes.differing_numbers`), the
claim is weak with "the page text (OCR) reads 1044 here, not 1944: check the scan". Neither reading is taken on
trust: a person looks. On a page with a text layer the text is exact, so the same mismatch is a misquote and the
claim isn't proven.

## Fields

```mermaid
flowchart LR
    T[template or your fields<br/>name, type, description] --> SC[a strict schema, built per field set:<br/>value, quote, page for each]
    SC --> M[model reads the document's pages]
    M --> V2[verify each value<br/>quote on the page?<br/>value in the quote? right type?]
    V2 --> DB2[(field_values)]
    DB2 --> X[table: one row per document,<br/>+ an Evidence sheet]
```

A value is **verified** when its quote is on the page and the value is in the quote (numbers exactly, dates in any
printed form, text fuzzy), **weak** or **unverified** when not, and **missing** when the document doesn't say.

## Review and feedback

```mermaid
flowchart LR
    E[reading<br/>+ checks] --> DUP[duplicate check<br/>against earlier invoices]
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
| Corrections | `corrections.py` | invoice or statement + `{path: value}` → re-checked result, status `pending`, rows in `corrections` |
| Feedback | `corrections.py` | store → corrections per field, field accuracy on approved invoices, an eval set |

Pages are stored with their words and the original file, so a quote or a correction can be found on the page later,
and an approved invoice can be re-extracted by the evals.

## Design decisions

1. **The model returns values and quotes, never boxes.** Asked directly where the grand total is, Haiku 5.5 put its
   box on the right spot for 11 of 28 invoices; grounding got 24 (`evals/vs_chat.py`). The model says what and where
   in words; code finds those words on the page and takes the box from there. Something that can't be found is a
   warning sign, not something to hide.
2. **Every sentence of an answer is checked.** A model that's asked to quote usually quotes right (the chat way got
   68 of 68 in `evals/doc_eval.py`), but "usually" means you have to check every one yourself. So the answer comes as
   claims with quotes, and code checks each quote and each number. A claim that fails is shown as "not proven", not
   dropped silently, and `--strict` leaves it out.
3. **A summary is not proof.** The first read's summary and key facts are the model's own words. Key facts are shown
   only with their quote's status, and an answer that quotes another document's summary isn't verified. An invoice's
   or statement's summary is different: it's built from fields that were each found on the page and checked.
4. **Checks are code, not another model call.** "Do the line items add up?" and "does each balance follow from the
   row before?" have exact answers, every time. A GSTIN's check character caught both digits the model misread on
   phone photos, which the model, having misread them, had no way to notice.
5. **Confidence comes from evidence.** We don't ask the model how sure it is. `high`: found on the page and every
   check covering it passed. `medium`: found, but no check covers it. `low`: not found, or a check failed.
6. **When we can't verify, we say so.** A failed check, a value not found on the page, a page where most key facts
   can't be found, injection-looking text: each sends the document to review. One unproven key fact doesn't (it's
   shown as unproven); the eval showed that flagging it sent 8 of 10 documents to review and buried real warnings.
7. **Numbers in answers are computed, not generated.** For "how much did we pay X" or "how much went out in April",
   the plan becomes a parameterized SQL query over invoices or bank transactions and the sums are done in Python; the
   model only phrases the result. It's told never to do arithmetic.
8. **One general read, special reads only where there's arithmetic.** Agreements, letters and policies differ too
   much for one schema, and a schema per kind never ends. Custom fields cover the "I need these values from every
   lease" case with a schema built at run time.
9. **The document is data.** The system prompts say so, injection-looking lines are flagged, and output is
   constrained to a schema, so a hostile document can at worst get a wrong value, which the checks then catch.
10. **Boxes are normalized** (0–1, origin top-left), so they don't depend on render DPI. On tilted photos, OCR
    reads the straightened page and its boxes are rotated back onto the photo the user sees.
11. **Exports are stricter the closer they get to the books.** Excel and CSV include documents still waiting for
    review, marked as such. Tally only takes invoices that passed their checks or that a person approved, and only
    if they balance. Text from documents never becomes a spreadsheet formula, and XML is built with an XML library.
12. **People's corrections are data, not just fixes.** Each one is recorded and never edited; a changed document
    needs approving again. Approved invoices become eval labels.
13. **Nothing counts as better until the evals say so.** Every OCR setting was chosen by measuring how many true
    values could be found on the eval scans, and the general-document eval found five real problems (see
    `evals/README.md`) before anyone used it.

## Field paths

Citations, checks and confidence refer to values by path: `total`, `seller_gstin`, `line_items[2].amount`,
`closing_balance`, `transactions[3].balance`, `key_facts[0]`. `models.flatten(data)` turns an `Invoice` or
`BankStatement` into `{path: value}`, and every stage uses the same paths.

## Example result

Reading `evals/docs/general/rent-pune.pdf` with Haiku 5.5 (trimmed to one of its 12 key facts; 11 were proven):

```json
{
  "document_id": "1b7e40c95a2d",
  "doc_type": "other",
  "title": "Rent agreement, Flat No. 504, Ashoka Heights, Baner Road, Pune",
  "summary": "A rent agreement made at Pune on 12 April 2026 between Mr. Suresh Deshpande (Landlord) and Ms. Kavya Iyer ...",
  "key_facts": [{"label": "Monthly rent", "value": "Rs. 28,500 (Rupees Twenty Eight Thousand Five Hundred only)",
                 "quote": "The Tenant shall pay a monthly rent of Rs. 28,500 (Rupees Twenty Eight Thousand Five Hundred only),",
                 "page": 1}],
  "citations": {"key_facts[5]": {"path": "key_facts[5]",
                                 "text": "The Tenant shall pay a monthly rent of Rs. 28,500 (Rupees Twenty Eight ...",
                                 "bbox": {"page": 1, "x0": 0.084, "y0": 0.193, "x1": 0.875, "y1": 0.221}}},
  "confidence": {"key_facts[5]": "high"},
  "needs_review": false,
  "usage": {"model": "anthropic/claude-haiku-5.5", "calls": 1, "cost_usd": 0.0023, "seconds": 13.4}
}
```
