# Roadmap

Each milestone ends with something you can run and show. Tick it off in the README's status table when it's done.

## 0. Scaffold (done)
`invoicelens pages invoice.pdf` shows each page's size and the words in its text layer. CI runs the tests on every
push.

## 1. LLM extraction (`llm.py`)
Send the page images to a vision model and get back a validated `Invoice`.
**Done when:** `invoicelens extract invoice.pdf` prints the invoice JSON, with token usage.
Learn: image content blocks, structured outputs, writing extraction prompts.

## 2. Grounding (`grounding.py`)
Find every extracted value among the page's words and return its box.
**Done when:** `tests/test_grounding.py` passes (remove its `xfail` marker) and most fields on a digital PDF get a
citation.
Learn: text normalization, fuzzy matching (rapidfuzz), handling values printed more than once.

## 3. OCR for scans (`ocr.py`)
Pages without a text layer (scans, phone photos) get words from Tesseract.
**Done when:** a scanned invoice gets citations too.
Learn: OCR output, confidence filtering, image preprocessing (deskew, contrast).

## 4. Checks and confidence (`checks.py`)
Line items add up to the subtotal; subtotal plus GST equals the total; CGST equals SGST; GSTINs are valid. Then a
high / medium / low tier for every field.
**Done when:** `tests/test_checks.py` passes and a tampered invoice gets flagged.

## 5. Evals (`evals/`)
Label 30-50 invoices by hand (synthetic or public samples only, never real customer data). Measure:
- accuracy per field, and overall
- the model alone against the full pipeline
- Claude Opus 5.5 against Claude Haiku 5.5 (accuracy against cost per page)
- how often `high` confidence is actually right

**Done when:** the README has a results table you can defend in an interview.

## 6. Demo (`server.py`, `web/`)
A page where you upload an invoice and see the fields with their boxes drawn on the page. Deploy it (Hugging Face
Spaces, Render or Fly.io), with an upload size limit and your API key kept server-side.

## 7. Write-up
A short post: the problem, the architecture, the numbers, and what didn't work. Link it from the README and the
resume.
