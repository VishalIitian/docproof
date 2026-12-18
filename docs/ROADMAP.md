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
- Evals: 30 synthetic invoices, Haiku 5.5 vs Opus 5.5

## Next

| Idea | Why |
|---|---|
| Label 20–30 real invoices | the synthetic set is too easy to tell models apart; real accuracy is unknown |
| Multi-page invoices in the evals | the code handles them, but nothing measures it |
| Per-user access (accounts, each user sees their own invoices) | needed before more than one person uses a server |
| Vendor rules ("Acme always charges 18%") | catch errors the arithmetic can't |
| Duplicate-invoice detection (same seller + number + total) | a common real-world fraud and a cheap check |
| Batch API for bulk uploads | half the price for jobs that can wait |
| Import the Tally export into a real Tally Prime test company | the XML follows the format but is untested there |
| GSTR-2B reconciliation (match invoices against the GST portal's list) | input tax credit is only valid if the supplier filed |
| Zoomed re-reads where two reads must agree (as ReadAnyDoc does) | fix doubtful values like misread GSTINs instead of only flagging them |
| A stronger model for handwritten pages | small shops' bills are often handwritten |
