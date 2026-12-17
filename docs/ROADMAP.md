# Roadmap

## Done (v0.1)

- Vision extraction to a strict schema, through FastRouter or Anthropic directly
- Grounding: a box on the page for every value
- OCR for scans and phone photos (lighting cleanup, deskew)
- Checks: sums, GST split, GSTIN checksum; confidence per field
- Guardrails: input limits and type sniffing, prompt-injection scan, sanity checks, PII masking in logs, review queue
- Storage and RAG: SQL for totals, hybrid search for everything else, cited answers that know about review status
- Web page, HTTP API with optional key, MCP server, CLI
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
| Export to CSV / Tally | where the data actually needs to go |
