# MongoDB import reconciliation

- Snapshot: `2026-12-05T21-47-58Z`
- Generated: 2026-12-05T21:54:54.362383+00:00
- Result: **PASS**

## Per-tab reconciliation

| Sheet | Tab | Rows read | Provenance rows | Rejected | Result |
|---|---|---:|---:|---:|---|
| charities | Filtered Charities | 6417 | 6417 | 0 | PASS |
| charities | Outreach Tracking | 3613 | 3613 | 0 | PASS |
| charities | Consulting Companies | 119 | 119 | 0 | PASS |
| charities | Consulting Tracking | 0 | — | — | SKIP (empty: created by GMailer, never used (0 data rows)) |
| charities | Venue Sources | 80 | 80 | 0 | PASS |
| charities | Venues | 80 | 80 | 0 | PASS |
| charities | Venue Tracking | 0 | — | — | SKIP (empty: never used (venue program closed)) |
| sponsors | Nonprofits | 898 | 898 | 0 | PASS |
| sponsors | Companies | 809 | 809 | 0 | PASS |
| sponsors | Tracking | 19 | 19 | 0 | PASS |
| sponsors | Forms | 13 | 13 | 0 | PASS |
| alumni | Alumn | 245 | 245 | 0 | PASS |
| alumni | Tracking | 267 | 267 | 0 | PASS |
| volunteers | Volunteer | 128 | 128 | 0 | PASS |
| volunteers | Tracking | 1 | — | — | SKIP (headerless-empty: the double-send trap; expected to have 0 rows) |
| volunteers | Alum | 275 | 275 | 0 | PASS |
| channels | Volunteer Channels | 26 | 26 | 0 | PASS |
| channels | University Career Centers | 6 | 6 | 0 | PASS |
| channels | University Tracking | 6 | 6 | 0 | PASS |
| channels | Sheet1 | 0 | — | — | SKIP (empty: dead tab (0 rows, no header)) |
| groups | Group | 7 | 7 | 0 | PASS |
| groups | Tracking | 7 | 7 | 0 | PASS |
| colleges | College | 6 | 6 | 0 | PASS |
| colleges | Tracking | 6 | 6 | 0 | PASS |

## Collection totals

| Collection | Documents | Expected from snapshot |
|---|---:|---:|
| campaigns | 11 | 0 |
| organizations | 7342 | 7342 |
| people | 268 | 268 |
| outreach | 3918 | 3918 |
| suppressions | 0 | 0 |
| channels | 26 | 26 |
| forms | 13 | 13 |
| runs | 24 | 0 |
| settings | 3 | 0 |

## Warnings

- Ledger emails with no matching organization/person (orphans): 15 (warning, not a failure — historical bounces deleted rows).
- Merged source groups: 819.
