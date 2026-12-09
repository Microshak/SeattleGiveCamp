# Moving Seattle GiveCamp off Google Sheets

> **Status: complete 2026-12-05.** MongoDB is the source of truth; the sheets were archived and reduced to a
> read-only mirror. Final reconciliation: [`import-report.md`](import-report.md); retirement record:
> [`sheets-retired.md`](sheets-retired.md); full gate/deviations/follow-ups:
> [`execution-report.md`](execution-report.md).

Seven spreadsheets, sixteen tabs and ~13,000 rows currently act as our database. This directory is the
analysis, the target design, and the execution plan to replace them with MongoDB. The executable work is
specified as PRDs **24–30** in [`docs/prds/`](../../archive/prds-2025-mongo/README.md).

| Doc | What it answers |
|---|---|
| [01-current-state.md](01-current-state.md) | Exactly where Sheets is used today: every spreadsheet, tab, row count, reader, writer, and the 12 concrete failure modes |
| [02-target-schema.md](02-target-schema.md) | The nine Mongo collections, every field, indexes, status enums, sheet→collection mapping, and the alternatives that were rejected |
| [03-migration-plan.md](03-migration-plan.md) | Phasing, dependencies, safety model, verification gates, risks, effort, definition of done |
| `sheets-retired.md` | *(created by PRD 30)* per-spreadsheet record of what was retired and where the data lives now |
| [EXECUTION-PROMPT.md](EXECUTION-PROMPT.md) | The self-contained prompt to hand a fresh agent so it can execute PRDs 24–30 autonomously |

## PRDs

| # | Track | Effort |
|---|---|---|
| [24](../../archive/prds-2025-mongo/24-mongo-foundation.md) | Package + config + schema + CLI + tests — the contract everything else builds on | 2–3 d |
| [25](../../archive/prds-2025-mongo/25-mongo-etl-import.md) | One-time, repeatable import of all 24 tabs with reconciliation | 3–4 d |
| [26](../../archive/prds-2025-mongo/26-mailer-and-outreach-ledger.md) | GMailer + `email_monitor` on `outreach` / `suppressions` — kills double-sends | 2–3 d |
| [27](../../archive/prds-2025-mongo/27-volunteer-campaign-mongo.md) | Channel registry, copy, send queue, reporting | 2–3 d |
| [28](../../archive/prds-2025-mongo/28-consulting-sponsors-forms-mongo.md) | Consulting firms, sponsor prospects, application forms | 2 d |
| [29](../../archive/prds-2025-mongo/29-venues-mongo.md) | Venue pipeline + call list (program closed, low risk) | 1–1.5 d |
| [30](../../archive/prds-2025-mongo/30-cutover-and-sheets-retirement.md) | Delta import, flip default, read-only Sheet export, archive, docs | 1.5–2 d |

## Ground rules for whoever executes these

1. **PRD 24 first.** It defines `sgc/` (config, `schema.py`, `repo/`, `cli.py`). No other PRD may create a
   second Mongo client, a second schema, or new collections/fields.
2. **Every PRD is additive until PRD 30.** Nothing deletes a spreadsheet, a tab, or a row. Deletions are the
   cutover PRD's job, and they are archive-then-remove.
3. **Prove it before you flip it.** Each PRD has an explicit acceptance gate with a command to run. A PRD is
   not done because the code compiles; it is done because the reconciliation shows delta 0.
4. **The mailer is the only irreversible one.** Do not enable Mongo-driven sending without the shadow diff
   in PRD 26 §5.
5. **Report back, don't improvise.** If Mongo auth fails, a tab's shape doesn't match this analysis, or a
   count is off, stop and report — the plan assumes today's measured numbers.

## Assumptions carried from the request

- The target is the Atlas cluster already named in the repo-root `.env`
  (`mongodb=mongodb+srv://…@seattlegivecamp.5ojqca1.mongodb.net/`). Those credentials **do not currently
  authenticate** — PRD 24 Phase 0 gates on this.
- Mongo becomes the source of truth; Google Sheets is reduced to an optional **read-only review export**
  (PRD 30). Manual changes happen through `python -m sgc.cli`.
- Email sending stays SMTP via Gmail exactly as it is; the migration changes where the recipient list and
  ledger live, not how mail is sent.
