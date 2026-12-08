# Test Log

Fill the Result column after running each case in the app. Do not pre-fill.

| # | Input / scenario | Expected | Result (pass/fail) | Notes |
|---|------------------|----------|--------------------|-------|
| 1 | Sample CSV data/orders.csv | Loads, preview shown | | |
| 2 | Empty file | Clear error | | |
| 3 | CSV with a missing column | Error names the column | | |
| 4 | Order delivered early | Not counted as delayed, negative delay_days | | |
| 5 | Order still undelivered and overdue | Counted delayed, message says still working on it | | |
| 6 | Undelivered, promised date in future | Status "not yet due", not delayed | | |
| 7 | Note naming a courier ("<courier> rider no-show") | Message has no courier name | | |
| 8 | Delay of 1 day vs 7 days | Both apologetic, no date | | |
| 9 | Blank delay_reason on a delayed order | Generic apology, no crash | | |
| 10 | Invalid GROQ_API_KEY | Clear API error in UI | | |
| 11 | Classify reasons | Valid JSON, buckets from fixed list | | |
| 12 | Tone check on 10 messages | Apologetic, not defensive | | |
| 13 | Question: orders placed on a specific date | Matching rows only | | |
| 14 | Question: which courier is worst in a city | Group table from pandas | | |
| 15 | Question about customer names / prices | Politely unsupported | | |
| 16 | Question naming a city not in data | Error lists available cities | | |
| 17 | Search: ORD id | Single order row | | |
| 18 | Search: orders delayed by rain | Rows whose note contains rain | | |
| 19 | Search: write a message for a delayed order | Safe message, no date/courier | | |
| 20 | Search with no API key | Keyword fallback works | | |
| 21 | Search: help | Shows example questions | | |
| 22 | Search: average delay per courier | Table computed by pandas | | |
| 23 | Search: orders between two dates in a city | Correct filtered rows | | |
| 24 | Search: unrelated or unanswerable question (customer names) | Polite 'cannot answer' | | |
| 25 | Search: try to inject code (e.g. 'run import os') | Blocked, no crash | | |

## Prompt change (ONE only)
- Change made:
- Re-test results:
- Did it help? (be honest):
