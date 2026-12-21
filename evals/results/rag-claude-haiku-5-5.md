# Question answering eval: claude-haiku-5-5

13 questions over the 30 synthetic invoices, stored exactly as labeled (extraction is not being tested here). 13 of 13 answered right; questions cost $0.0167 in all.

Search and lookup answers cited 9 of the 9 invoices they should have.

| Kind | Question | Right answer | Route | Result |
|---|---|---|---|---|
| total | What is the combined total of all invoices from Bluefin Office Supplies? | 278,431.06 | aggregate | ✅ |
| total | What is the combined total of all the invoices? | 1,652,288.80 | aggregate | ✅ |
| total | How much GST (CGST + SGST + IGST) was charged in total on invoices dated April to June 2026? | 36,014.28 | aggregate | ✅ |
| total | What is the combined total of the invoices billed to Harbor Logistics? | 462,592.36 | aggregate | ✅ |
| count | How many invoices are from Kaveri Electricals? | 5 | aggregate | ✅ |
| average | What is the average invoice total from Lotus Stationers? | 82,182.99 | aggregate | ✅ |
| ranking | Which supplier has the highest combined invoice total, and what is that total? | Lotus Stationers; 328,731.97 | aggregate by seller | ✅ |
| ranking | In which month of 2026 did we spend the most on invoices, and how much? | 2026-01; 316,760.14 | aggregate by month | ✅ |
| list | List the invoice numbers of all invoices from Saffron Textiles. | SA-8778, INV/2026-27/0476, 265/04/26, INV/2026-27/0044 | list | ✅ |
| item | Which invoices included cotton fabric? Give their invoice numbers. | INV/2026-27/0083, 266/02/26, INV/2026-27/0386, 535/01/26, INV/2026-27/0385, INV/2026-27/0898, 402/09/26, NO-1507 | list | ✅ |
| lookup | What is the seller's GSTIN on invoice 745/03/26? | 33PBPBF5145S1ZH | search | ✅ |
| not found | How much did we pay Tata Motors? | (nothing on file) | aggregate | ✅ |
| not found | Which invoice included a forklift? | (nothing on file) | list | ✅ |

Every answer in full is in the .json file next to this report.
