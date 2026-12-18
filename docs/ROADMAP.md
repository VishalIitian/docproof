# Roadmap

## Done

- Vision extraction to a strict schema, through FastRouter or Anthropic directly
- Grounding: a box on the page for every value
- OCR for scans and phone photos (lighting cleanup, deskew)
- Checks: sums, GST split, GSTIN checksum; confidence per field
- Guardrails: input limits and type sniffing, prompt-injection scan, sanity checks, PII masking in logs, review queue
- Storage and RAG: SQL for totals, hybrid search for everything else, cited answers that know about review status
- Web page, HTTP API with optional key, MCP server, CLI
- Export: Excel, CSV, Tally XML (supplier ledgers and purchase vouchers)
- Duplicate-invoice detection (same seller + number, or same seller + date + total, across different files)
- Corrections on the web page, CLI and API, with an audit trail, re-approval, feedback stats and eval-label export
- Question-answering eval (13 questions, known answers); averages and item questions answered from the line items
- Evals: 30 synthetic invoices, Haiku 5.5 vs Opus 5.5

## Next

| Idea | Why |
|---|---|
| Add and remove line items in corrections | today a missed row can't be added |
| Label 20–30 real invoices | the synthetic set is too easy to tell models apart; real accuracy is unknown |
| Multi-page invoices in the evals | the code handles them, but nothing measures it |
| Per-user access (accounts, each user sees their own invoices) | needed before more than one person uses a server |
| Vendor rules ("Acme always charges 18%") | catch errors the arithmetic can't |
| Batch API for bulk uploads | half the price for jobs that can wait |
| Import the Tally export into a real Tally Prime test company | the XML follows the format but is untested there |
| GSTR-2B reconciliation (match invoices against the GST portal's list) | input tax credit is only valid if the supplier filed |
| Zoomed re-reads where two reads must agree (as ReadAnyDoc does) | fix doubtful values like misread GSTINs instead of only flagging them |
| A stronger model for handwritten pages | small shops' bills are often handwritten |
