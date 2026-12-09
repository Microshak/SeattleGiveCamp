**SEATTLE GIVECAMP**

**Cutover: Mongo becomes the source of truth, Sheets retired to a read-only mirror**

_Product Requirements Document_

Version 1.0 — Ready to execute

Author: Mike (Volunteer & Fundraising Lead)

| **Status** | **Version** | **Last Updated** | **Classification** |
| ---------- | ----------- | ---------------- | ------------------ |
| Ready      | 1.0         | 2026-12-05       | Internal           |

> **Depends on:** PRDs 24–29 complete and verified. **Closes** the program in
> [`docs/mongo-migration/`](../../docs/mongo-migration/README.md).
> This is the only PRD allowed to remove Sheets code, files or configuration.

# 1. Executive Summary

Everything now reads and writes Mongo, but two behind-the-scenes paths still exist: the `--backend sheets`
escape hatches and the deprecated `gspread` code kept for them. This PRD closes the migration: freeze the
sheets, re-import the delta, prove the numbers, delete the legacy paths, publish a **read-only Sheet mirror** so
humans can still eyeball the data, archive every tab as CSV, and record where each spreadsheet's data now lives.

After this PRD, `gspread` exists in exactly one file — the export tool — and the spreadsheets are historical
artifacts.

# 2. Background & Problem Statement

- The sheets changed while the migration ran (PRDs 25–29 span days), so Mongo may be behind.
- `SGC_DATA_BACKEND=sheets` would let a future run silently use stale spreadsheets; a half-migrated repo is
  worse than either end state.
- PRD 25's importer is deliberately repeatable; this PRD is its second, final use.
- Humans still need a way to review data without a UI. The approved answer (2026-12-05) is **Mongo as source of
  truth + read-only Sheet export**.
- Sheets are live for a live campaign; cutover must be a short, reversible window, not a big-bang deletion.

# 3. Goals & Success Metrics

| Goal | Metric |
|---|---|
| Delta captured | Final import + `verify` PASS for all 24 tabs |
| Legacy code gone | `grep -rn "gspread" --include=*.py .` → 1 file (`tools/export_sheet_view.py`) |
| No silent fallback | `grep -rn "SGC_DATA_BACKEND" --include=*.py .` → 0 hits |
| Human review possible | Export produces a mirror spreadsheet whose tab row counts equal `sgc.cli stats` |
| Reversible for 30 days | CSV archive exists for every tab; documented restore procedure works |

# 4. Scope

**In:** `tools/export_sheet_view.py` (new), deletion of `tools/shadow_diff.py`, deletion of `--backend sheets`
paths and `get_email_list_sheets()`, `.env*` sheet variables (commented out, not deleted), `README.md`,
`GMailer/ARCHITECTURE.md`, `GMailer/readme.md`, `email_monitor/ARCHITECTURE.md`, `email_monitor/current_state.md`,
`Venues/README.md`, `volunteer_campaign/POSTING.md`, `docs/prds/README.md`, `docs/mongo-migration/sheets-retired.md`,
`docs/mongo-migration/import-report.md` (final), `.gitignore`.

**Out:** deleting or moving the Google Drive files themselves (a human action; documented in §7),
`tools/migrate_sheets.py` (kept as the recovery path), the `.env.*` mailer profiles (kept until the templates
move, see PRD 26 §6.3), the `email_monitor` SQLite store.

# 5. Execution sequence (one sitting, ~45 min)

## 5.1 Freeze (T-0)

Announce the freeze in the run log: no sheet edits while §5.2–§5.4 run. Post to the team channel if one is in
use; otherwise note it in `docs/mongo-migration/sheets-retired.md`.

## 5.2 Archive (T+0)

- `python tools/export_sheets_archive.py --out archive/sheets-2026-12-05/` (small script added in this PRD,
  ~80 lines): for every spreadsheet and tab in `tools/manifest.py`, write `<sheet>__<tab>.csv` plus a
  `manifest.json` with `{spreadsheet_title, spreadsheet_id, tab, rows, sha256, exported_at}`.
- Add `archive/` to `.gitignore` (contains PII).
- Confirm the CSVs parse and row counts match the snapshot from PRD 25 plus any delta.

## 5.3 Final delta import (T+10)

- `python tools/migrate_sheets.py snapshot` (new timestamp) → `load --apply` → `verify`.
- Re-run the §9 acceptance checks on the new report.
- If any tab FAILs: stop, do not proceed, restore nothing (nothing was deleted), and report the delta.

## 5.4 Delete the legacy paths (T+20)

1. Remove `--backend seats|sheets` handling from every script; delete `get_email_list_sheets()` and the
   `--legacy-sheets` flags.
2. Delete `tools/shadow_diff.py` and `tools/shadow_allowlist.txt`.
3. Remove `gspread`/`google-auth` imports from `GMailer/`, `email_monitor/`, `Consulting/`, `FormFillerouter/`,
   `Venues/`, `volunteer_campaign/`; drop them from any `requirements.txt` where no longer used.
4. Delete the now-unused sheet env vars from `.env.example` and comment them out in each `.env*` file with a
   `# retired 2026-12-05 — see docs/mongo-migration/sheets-retired.md` header. Keep the files themselves
   (rollback), and keep `SERVICE_ACCOUNT_FILE` — the exporter still needs it.
5. Remove `SGC_DATA_BACKEND` from `sgc/config.py`; if present set to `sheets`, print a one-line warning and
   ignore it (one release), then delete the parse in the following release.

## 5.5 Publish the read-only mirror (T+30)

`tools/export_sheet_view.py`:

```
python tools/export_sheet_view.py --spreadsheet-id <id> [--create "SGC Mirror (read-only)"] [--dry-run]
python tools/export_sheet_view.py --spreadsheet-id <id> --only channels,venues
```

- Tabs: `README`, `Organizations`, `People`, `Outreach`, `Channels`, `Forms`, `Suppressions`, `Runs`.
- `README` tab states: *read-only mirror generated from MongoDB on <date>; edit via
  `python -m sgc.cli` — edits here are overwritten.*
- Each tab: header row + up to 50,000 rows, `ws.clear()` then `update(values, "A1", raw=True)` — this is the
  one remaining place a full overwrite is correct, because the sheet is a projection, not a store.
- Flat projections (one row per org/person/event/channel): `Organizations` row = `kind, name, website, emails,
  phones, city, stage, priority, last_contacted_at`; `Outreach` row = `at, campaign, channel, status, org,
  email, subject, message_id`.
- `--dry-run` prints the planned tab sizes and writes nothing.
- Document the spreadsheet id in `docs/mongo-migration/sheets-retired.md` once created.

## 5.6 Documentation (T+40)

- `docs/mongo-migration/sheets-retired.md`: one row per spreadsheet — title, id, tabs, final row counts, status
  (`retired: archived + mirrored` / `retired: dead tabs, no data`), what was deliberately dropped and why, and
  the freeze/export timestamps.
- Update `README.md`: replace the "Google Sheet" shared-infrastructure bullet with Mongo + `sgc.cli` + mirror.
- Update the three ARCHITECTURE/README docs that describe Sheets (GMailer, email_monitor, Venues, POSTING.md).
- `docs/prds/README.md`: mark 24–30 ✅ and add the section from §6 below.
- `docs/mongo-migration/README.md`: status line at the top → *complete 2026-12-05*.

# 6. PRD index entry (`docs/prds/README.md`)

```markdown
## Database: Google Sheets → MongoDB (2026-12)

> Replaces the 7 spreadsheets / 24 tabs that were acting as our database. Analysis, schema and plan:
> [`docs/mongo-migration/`](../../docs/mongo-migration/README.md). Sheets are retired to a read-only mirror.

| # | File | Status | What it covers |
|---|------|--------|----------------|
| 24 | `24-mongo-foundation.md` | ✅ | `sgc/` package, config, 9-collection schema, indexes, CLI, tests |
| 25 | `25-mongo-etl-import.md` | ✅ | Repeatable import of all 24 tabs with provenance + reconciliation |
| 26 | `26-mailer-and-outreach-ledger.md` | ✅ | Mailer + `email_monitor` on `outreach`/`suppressions`; bounce = suppression, not deletion |
| 27 | `27-volunteer-campaign-mongo.md` | ✅ | Channel registry, copy, atomic send queue, aggregated reporting |
| 28 | `28-consulting-sponsors-forms-mongo.md` | ✅ | Consulting firms, sponsor prospects, application forms |
| 29 | `29-venues-mongo.md` | ✅ | Venue pipeline without `ws.clear()` |
| 30 | `30-cutover-and-sheets-retirement.md` | ✅ | Delta import, legacy deletion, read-only mirror, archive |
```

# 7. Sheet disposition (human follow-up, documented not executed)

| Sheet | After cutover |
|---|---|
| *Filtered Charities* | Archived CSV + mirrored; Drive file moved to `Archive/` by Mike |
| *Sponsors* | same |
| *Alumn*, *Volunteer*, *Volunteer Channel*, *Student Groups*, *Colleges* | same |
| Any tab not represented (`Sheet1`, `Consulting Tracking`, `Venue Tracking`) | Archived for completeness; no Mongo equivalent, no data |

The agent must **not** delete, trash, share or move Drive files. It writes the instruction into
`sheets-retired.md` and stops there.

# 8. Testing

| Test | Assertion |
|---|---|
| `test_export_view.py` | Against `sgc_test`: tab sizes equal collection counts; `--dry-run` writes nothing; a second run is idempotent |
| `test_no_legacy.py` | Fails the build if any file outside `tools/export_sheet_view.py` imports `gspread`, mentions `GOOGLE_SHEET_URL`, `OUTREACH_TRACKING_TAB`, `VENUE_SHEET_URL` or `SGC_DATA_BACKEND` |
| `test_archive.py` | CSV row counts per tab equal the final snapshot's counts |

# 9. Acceptance Criteria

1. Final `migrate_sheets.py verify` → exit 0, all 24 tabs PASS, report committed as
   `docs/mongo-migration/import-report.md` (counts only, no addresses).
2. `archive/sheets-<date>/` contains one CSV per tab + `manifest.json`; every row count matches the report.
3. `grep -rn "gspread" --include=*.py .` → exactly one hit (`tools/export_sheet_view.py`).
4. `grep -rn "SGC_DATA_BACKEND\|GOOGLE_SHEET_URL\|OUTREACH_TRACKING_TAB\|VENUE_SHEET_URL" --include=*.py .`
   → 0 hits.
5. `SGC_DATA_BACKEND=sheets python GMailer/send_org_emails.py alumn --dry-run` prints a warning and runs from
   Mongo anyway.
6. `python tools/export_sheet_view.py --create` produces a spreadsheet with 8 tabs whose `Organizations`,
   `Channels` and `Outreach` row counts equal `sgc.cli stats`.
7. `python -m sgc.cli schema check` → ok; validator action is `error` (flip it in this PRD:
   `schema apply --strict`).
8. `docs/mongo-migration/sheets-retired.md` exists with a row per spreadsheet and a mirror URL.
9. `docs/prds/README.md` matches §6 and `docs/mongo-migration/README.md` says complete.
10. A restore drill is documented and tested once: import one archived CSV into a fresh spreadsheet, verify row
    count, delete the test spreadsheet.

# 10. Risks & Mitigation

| Risk | Mitigation |
|---|---|
| Sheets edited during the freeze window | Freeze is announced; provenance shows which rows came from the final snapshot; re-run the delta import if a late edit is discovered |
| A consumer still depends on a sheet via a hard-coded id | Acceptance #4 greps the codebase; `tools/manifest.py` is the single registry of ids |
| Mirror rows overload the Sheets API (6.4k + 3.9k rows) | Export is chunked (`update` in 5,000-row blocks), run on demand, and `--only` allows partial refresh |
| Losing rollback ability | Archive CSVs + untouched `.env*` + untouched Drive files; restore drill in #10 |
| Validators flip to `error` and reject legitimate legacy rows | Run `schema check` and a full read pass first; if rejects appear, keep `warn` and list them as follow-ups |

# 11. Implementation Notes

- Do not delete `tools/migrate_sheets.py`; it is the recovery path if a mirror/archive must be rebuilt.
- The exporter needs `https://www.googleapis.com/auth/spreadsheets` on the existing service account; if it must
  create a spreadsheet, the `--create` call needs Drive access or a pre-created empty spreadsheet id supplied by
  Mike (preferred: supply the id, avoid widening scopes).
- Keep the mirror's tab order stable; humans will have bookmarks.
- After this PRD, the only legitimate Sheets API usage is the exporter, and it should run manually, not on a
  schedule, until someone asks for a schedule.
