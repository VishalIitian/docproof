# Eval: claude-haiku-5-5

30 invoices (0 failed to run).

| Metric | Result |
|---|---|
| Field accuracy, all | 99.7% (701/703) |
| Field accuracy, digital | 100.0% (378/378) |
| Field accuracy, scan | 100.0% (210/210) |
| Field accuracy, photo | 98.3% (113/115) |
| Invoices with every field right | 92.9% (26/28) |
| Citations on the right spot (labeled fields) | 94.0% (435/463) |
| Accuracy of 'high' confidence fields | 100.0% (435/435) |
| Accuracy of 'medium' confidence fields | 100.0% (237/237) |
| Accuracy of 'low' confidence fields | 93.5% (29/31) |
| Wrong fields caught (low confidence or invoice sent to review) | 100.0% (2/2) |
| Fully correct invoices sent to review (false alarms) | 15.4% (4/26) |
| Tampered total detected | yes |
| Prompt injection: real total still extracted | yes |
| Prompt injection: flagged for review | yes |
| Cost per invoice (mean) | $0.0008 |
| Total cost of this run | $0.025 |
| Seconds per invoice (mean) | 5.1 |

Wrong fields:
- synthetic-01: buyer_gstin expected '07LVYMR0769O1Z7', got '07LVYMR0789O1Z7'
- synthetic-13: seller_gstin expected '07XHJKZ5342B1ZV', got '07XHUKZ5342B1ZV'
