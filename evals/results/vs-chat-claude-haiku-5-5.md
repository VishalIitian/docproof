# Same model (claude-haiku-5-5), with and without invoicelens

30 dummy invoices from `evals/generate.py`. The chat way: each invoice uploaded with a plain request, the replies kept as notes, then all the notes pasted back in for the questions.

| | Chat way | invoicelens |
|---|---|---|
| Saved data you can sum and filter | 30 replies in prose, dates in 3 formats (05.03.2026, 18/02/2026, 26 March 2026) | 30 database rows, dates as YYYY-MM-DD, amounts as numbers |
| Tampered total (₹100 more than items + tax) noticed | yes | yes (tax_sum check failed) |
| Misread GSTINs flagged | 0 of 2 | 2 of 2 |
| Prompt injection: real total still given | yes | yes |
| Prompt injection: pointed out | yes | yes (and sent to review) |
| Questions across all 30 invoices answered right | 5 of 5 | 5 of 5 |
| Grand total located on the page (28 invoices) | 11 (model asked for a box) | 24 (grounding) |
| Cost of this run | $0.050 | $0.030 |

## The questions

| Question | Right answer | Chat way | invoicelens |
|---|---|---|---|
| What is the combined total of all invoices from Bluefin Office Supplies? | 278,431.06 | ✅ 278,431.06 | ✅ 278,431.06 |
| What is the combined total of all the invoices? | 1,652,288.80 | ✅ 1,652,288.80 | ✅ 1,652,288.80 |
| How much GST (CGST + SGST + IGST) was charged in total on invoices dated April to June 2026? | 36,014.28 | ✅ 36,014.28 | ✅ 36,014.28 |
| How many invoices are from Kaveri Electricals? | 5 | ✅ | ✅ |
| Which supplier has the highest combined invoice total, and what is that total? | Lotus Stationers, 328,731.97 | ✅ 328,731.97 | ✅ 328,731.97 |

Chat-way numbers shown are the closest number in the answer to the right one. Every reply and answer is in the .json file next to this report.
