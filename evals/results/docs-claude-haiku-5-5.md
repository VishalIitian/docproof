# General documents: claude-haiku-5-5

14 fictional documents that aren't invoices (rent and leave-and-licence agreements, a 10-page commercial lease too long to read whole, offer letters, insurance schedules, a loan agreement, meeting minutes, bank statements), 5 of them scans or phone photos with no text layer, plus 3 invoices to check detection. docproof cost $0.085 in all; the chat way, $0.054.

## Reading

- Type detected right: 17/17 (100%).
- Key facts of the agreements, letters, policies and minutes: 122, of which 109 proven on the page, 0 close, 13 not proven.
- Bank statements read right (opening, closing, number of rows): 3/3 (100%). The tampered one was caught (balance_equation, running_balance); false alarms on the others: 0.

## Questions about one document

46 questions with an answer in the document and 14 without one; the same model, pages and questions both ways.

| | docproof | Chat way |
|---|---|---|
| Right answer | 46/46 (100%) | 46/46 (100%) |
| Right, counting only the claims docproof proved | 43/46 (93%) | (nothing is proved) |
| Quoted the sentence that holds the answer | 38/40 (95%) | 40/40 (100%) |
| Quotes given | 62 | 71 |
| Quotes not on the page | 0/62 (0%) | 0/71 (0%) |
| Quotes close but not exact | 1/62 (2%) | 0/71 (0%) |
| No answer in the document, and said so | 14/14 (100%) | 14/14 (100%) |
| Reader warned about an unproven claim | 4 answers | never |
| Warned that the tampered statement doesn't add up | 3/3 (100%) | 1/3 (33%) |

docproof warns because the statement failed its balance checks when it was read, so every answer built on it says so. The chat way only noticed when a question made it add up the rows itself.

In docproof a quote that isn't on the page makes its claim "not proven", shown in red, and `--strict` leaves it out. In a chat it reads the same as a real quote.

## Questions over all the documents at once

5 questions with no document chosen, so the search has to find the right one among 17: 5/5 (100%) right, 5/5 (100%) citing the right document. The chat way isn't scored here: it would need every document pasted into one chat.

## Custom fields

82 values from 8 documents, each template's fields against the label:

| Outcome | Values |
|---|---|
| verified, right | 75/82 (91%) |
| flagged, right | 3/82 (4%) |
| rightly blank | 4/82 (5%) |
| flagged, wrong | 0/82 (0%) |
| left blank | 0/82 (0%) |
| verified, WRONG | 0/82 (0%) |

## docproof's wrong answers

- rent-bengaluru: How much is the deposit? → The deposit is Rs. 1,60,000, which is five months' rent. The deposit is refundable on vacating. The scanned page's text was read by OCR, which reads the deposit amount differently from the image, so a person should check the deposit figure against the original.
- rent-pune: Who pays the society maintenance charges? → The Landlord, Mr. Suresh Deshpande, pays the society maintenance charges for Flat 504, Ashoka Heights.
- statement-tampered: What was the closing balance? → The closing balance of the statement for the period 2026-06-01 to 2026-06-30 was 44,501.00. The statement comes from a document marked as needing review, so this figure should be checked before it is relied on.

Every answer, reply, quote and value is in the .json file next to this report.
