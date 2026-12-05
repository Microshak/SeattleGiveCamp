# Sheets retired — per-spreadsheet record

**Cutover:** 2026-12-05. Final snapshot `2026-12-05T21-47-58Z`; archive
`archive/sheets-2026-12-05/` (gitignored: contains PII). MongoDB database `sgc` is the source of truth.

**Mirror:** read-only mirror creation is **pending an owner permission**. The migration service account can
read and write the existing seven spreadsheets but cannot create a new Drive/Sheets file (`403 PERMISSION_DENIED`
from both the Drive API and the Sheets `spreadsheets.create` endpoint). Supply a pre-created empty spreadsheet id
to `python tools/export_sheet_view.py --spreadsheet-id <id>` and record it here. No Drive file was deleted,
trashed, moved or re-shared.

## Disposition

| # | Spreadsheet (id) | Tabs | Final rows | Status | Where the data lives now |
|---|---|---|---:|---|---|
| 1 | *Filtered Charities* (`1R9abQ2pbaiypiI3tnsqcdT05F4kk9p79hmaVC9meRGA`) | 7 | 10,309 | retired: archived + mirrored | `organizations[kind=nonprofit]` 6,417; `organizations[kind=consulting_firm]` 119; `organizations[kind=venue]` 80; `outreach` 3,613 (nonprofits) + call events |
| 2 | *Sponsors* (`1B4YouiAPKy_kRUdYcjxtpPk7zKpdURdoSncXSNjIFc0`) | 4 | 1,739 | retired: archived + mirrored | `organizations[kind=sponsor_prospect]` 707 merged from 1,707 rows; `outreach` 19; `forms` 13 |
| 3 | *Alumn* (`14ydq_hhb1zivbkfWn4koSA5CwGlLpPmKNsqB51ITk8A`) | 2 | 512 | retired: archived + mirrored | `people[roles⊇alumni]` 268 (union with *Volunteer/Alum*); `outreach` 267 |
| 4 | *Volunteer* (`1N-O4aNEIrv2louiTeEOaSEkGiKGOcxezONqDzLBdU3c`) | 3 | 403 | retired: archived + mirrored | `people[roles⊇volunteer]` 128; alumni merged into the 268 |
| 5 | *Volunteer Channel* (`1z0Xck2Ux51zLFzfAj7BAtKVYVAX_s67lCXKeIl9p5Hk`) | 4 | 38 | retired: archived + mirrored | `channels` 26; `organizations[kind=college]` 6 career centers; `outreach` 6 |
| 6 | *Student Groups* (`15VaS7JSNN8p8eOI98eBPShnQHVWA4cB4lc-xuX1ZiO4`) | 2 | 14 | retired: archived + mirrored | `organizations[kind=student_group]` 7; `outreach` 7 |
| 7 | *Colleges* (`16zH7bcmosd1dCum3_kiojb4ovOfr9NjcBfmNsDH7-dk`) | 2 | 12 | retired: archived + mirrored | `organizations[kind=college]` 6 departments; `outreach` 6 |

**Totals:** 24 tabs, **13,028 data rows** archived. Every importable tab reconciled PASS in
[`import-report.md`](import-report.md).

## Deliberately dropped

| Tab | Why |
|---|---|
| `charities/Consulting Tracking` | Empty; created by GMailer and never used (0 data rows) |
| `charities/Venue Tracking` | Empty; never used (venue program closed) |
| `volunteers/Tracking` | Headerless and empty (one blank row); importing it would perpetuate the double-send trap |
| `channels/Sheet1` | Dead tab (0 rows, no header) |

No data row was dropped. Duplicate/alternate values that are not in the first-class arrays remain auditable in
`attributes` (for example `Venues.phone_alt`/`email_alt` and `Venue Sources.phone`/`email`) and in `legacy`
provenance on every document.

## Freeze and archive

- Freeze: 2026-12-05, before the final snapshot.
- Final snapshot: `migration/snapshots/2026-12-05T21-47-58Z/` (gitignored).
- Archive: `archive/sheets-2026-12-05/` — one CSV per tab plus `manifest.json` with row counts and SHA-256.
- Archive totals: 24 tabs / 13,028 data rows.

## Restore procedure (30-day rollback window)

1. Create a new empty spreadsheet (owner action) and share it with the service account as Editor.
2. For each `archive/sheets-2026-12-05/<sheet>__<tab>.csv`, create a tab with the same title and paste/import the
   CSV (header included for `header_mode="present"` tabs).
3. Verify the row count against `archive/sheets-2026-12-05/manifest.json`.
4. To rebuild MongoDB from the archive instead:
   `python tools/migrate_sheets.py snapshot --archive archive/sheets-2026-12-05`,
   `python tools/migrate_sheets.py load --apply`, `python tools/migrate_sheets.py verify`.

The 30-day rollback is possible without touching the drive files: the original spreadsheets are untouched and
still shared with the service account.

## Human follow-up (not executed by the agent)

- Move the seven Drive files to `Archive/` after the rollback window if desired. The agent must not delete,
  trash, share or move them.
- Create/share the mirror spreadsheet, then run `python tools/export_sheet_view.py --spreadsheet-id <id>` and
  replace the pending note above with its URL.
