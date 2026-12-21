# Roadmap

## Done

- Any document: a first read gives the type, a title, a summary and key facts, each proven on the page
- Answers in claims: every quote found on the page and boxed, every number checked; unproven claims marked, or left
  out with `--strict`; questions about chosen documents (short ones read whole)
- Custom fields: templates (rent agreement, offer letter, insurance policy, loan agreement) or your own, each value
  verified; tables to Excel or CSV with an Evidence sheet
- Bank statements: transactions, balance equation, every running balance, dates in order; spending questions
  computed in code; Excel and CSV export
- Invoices: vision extraction to a strict schema; grounding (a box for every value); sums, GST split, GSTIN checksum
- OCR for scans and phone photos (lighting cleanup, deskew, lines built on the straightened page)
- Answers on scans and photos read the page images too (up to 4 pages), and a number the OCR text reads differently
  from the model's quote is flagged for a person, not proven
- Guardrails: input limits and type sniffing, prompt-injection scan, sanity checks, PII masking in logs, review queue
- Storage and RAG: SQL for totals over invoices and transactions, hybrid search for everything else
- Web page, HTTP API with optional key, MCP server, CLI
- Export: Excel, CSV, Tally XML (supplier ledgers and purchase vouchers)
- Duplicate-invoice detection; corrections with an audit trail, re-approval, feedback stats and eval-label export
- Evals: 30 invoices (Haiku 5.5 vs Opus 5.5), invoice questions, 14 other documents (reading, answers, fields, the
  chat way on the same pages)

## Next

| Idea | Why |
|---|---|
| Label 20–30 real documents (public samples, or your own with permission) | the synthetic set is clean; real accuracy is unknown |
| Long scanned contracts in the evals | the 10-page lease is digital; a 30-page scan is where OCR and search get hard |
| Check that each number in a claim is attributed right, not only present | a claim that swaps two numbers from one quoted line would pass today |
| Re-read doubtful OCR values from a zoomed crop | "1,60.000" on a photo is flagged; a second look could prove it |
| Compare documents ("how does this lease differ from last year's?") | a common question the claim format could prove side by side |
| Add and remove rows in corrections | today a missed line item or transaction can't be added |
| Per-user access (accounts, each user sees their own documents) | needed before more than one person uses a server |
| Batch API for bulk uploads | half the price for jobs that can wait |
| Import the Tally export into a real Tally Prime test company | the XML follows the format but is untested there |
| GSTR-2B reconciliation (match invoices against the GST portal's list) | input tax credit is only valid if the supplier filed |
