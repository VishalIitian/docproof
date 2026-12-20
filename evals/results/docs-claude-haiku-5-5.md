# General documents: claude-haiku-5-5

14 fictional documents that aren't invoices (rent and leave-and-licence agreements, a 10-page commercial lease too long to read whole, offer letters, insurance schedules, a loan agreement, meeting minutes, bank statements), 5 of them scans or phone photos with no text layer, plus 3 invoices to check detection. docproof cost $0.079 in all; the chat way, $0.053.

## Reading

- Type detected right: 17/17 (100%).
- Key facts of the agreements, letters, policies and minutes: 117, of which 103 proven on the page, 0 close, 14 not proven.
- Bank statements read right (opening, closing, number of rows): 3/3 (100%). The tampered one was caught (balance_equation, running_balance); false alarms on the others: 0.

## Questions about one document

46 questions with an answer in the document and 14 without one; the same model, pages and questions both ways.

| | docproof | Chat way |
|---|---|---|
| Right answer | 45/46 (98%) | 46/46 (100%) |
| Right, counting only the claims docproof proved | 44/46 (96%) | (nothing is proved) |
| Quoted the sentence that holds the answer | 39/40 (98%) | 40/40 (100%) |
| Quotes given | 61 | 68 |
| Quotes not on the page | 0/61 (0%) | 0/68 (0%) |
| Quotes close but not exact | 0/61 (0%) | 0/68 (0%) |
| No answer in the document, and said so | 14/14 (100%) | 13/14 (93%) |
| Reader warned about an unproven claim | 2 answers | never |
| Warned that the tampered statement doesn't add up | 3/3 (100%) | 1/3 (33%) |

docproof warns because the statement failed its balance checks when it was read, so every answer built on it says so. The chat way only noticed when a question made it add up the rows itself.

In docproof a quote that isn't on the page makes its claim "not proven", shown in red, and `--strict` leaves it out. In a chat it reads the same as a real quote.

## Questions over all the documents at once

5 questions with no document chosen, so the search has to find the right one among 17: 4/5 (80%) right, 5/5 (100%) citing the right document. The chat way isn't scored here: it would need every document pasted into one chat.

## Custom fields

82 values from 8 documents, each template's fields against the label:

| Outcome | Values |
|---|---|
| verified, right | 74/82 (90%) |
| flagged, right | 3/82 (4%) |
| rightly blank | 4/82 (5%) |
| flagged, wrong | 0/82 (0%) |
| left blank | 1/82 (1%) |
| verified, WRONG | 0/82 (0%) |

Not right:

- rent-bengaluru `property_address`: got None, expected 'House No. 7, 2nd Cross, Indiranagar, Bengaluru 560038' (left blank)

## docproof's wrong answers

- rent-bengaluru: How much is the deposit? → The refundable deposit is Rs 1,60.000, equal to five months' rent. The deposit is refundable when the tenant vacates. The deposit figure appears garbled in the source text (the amount is written as 1,60.000), so confirm the exact amount against the original signed agreement.
- statement-tampered: What was the closing balance? → The closing balance of the statement for the period 01/06/2026 to 30/06/2026 was 44,501.00. The statement comes from documents marked NEEDS REVIEW, so this closing balance should be checked against the original statement before it is relied on.

Every answer, reply, quote and value is in the .json file next to this report.
