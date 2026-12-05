# MongoDB migration — execution report

**Date:** 2026-12-05 · **Database:** `sgc` on Atlas (`8.0.39-patch-a3d00565977`) · **Python:** 3.10.12
**Result:** PRDs 24–29 complete and verified. PRD 30 is complete except the **read-only mirror spreadsheet**,
which requires a Google permission the migration service account does not have (see Deviations/Follow-ups).

## Gate evidence

### PRD 24 — foundation

```
$ python -m sgc.cli ping
server version: 8.0.39-patch-a3d00565977
db: sgc
collections: 9
backend: mongo
exit=0

$ python -m sgc.cli schema apply --strict   # run twice
schema apply: ok
exit=0

$ python -m sgc.cli schema check
... validator=ok action=error (all 9 collections)
schema check: ok
exit=0
```

`pytest tests/ -q` → **123 passed** after PRD 30. `grep -rn "MongoClient(" --include=*.py` → only
`sgc/db.py`; `grep -rn "create_index\|collMod" --include=*.py` → only `sgc/schema.py`.

### PRD 25 — import

```
$ python tools/migrate_sheets.py verify --snapshot migration/snapshots/2026-12-05T21-47-58Z
PASS (20 importable tabs; 4 intentional SKIPs)
collections: {'campaigns': 11, 'organizations': 7342, 'people': 268, 'outreach': 3918,
              'suppressions': 0, 'channels': 26, 'forms': 13, 'runs': 24, 'settings': 3}
orphans: 15 (warning); duplicate groups: 819
verify: PASS
```

The import was run twice with identical counts and an identical content hash
(`e34a66c30609a86cf34b9aa40145f3aa9d0a294bebef6711a6c5ea0a921805f6`). All importable rows have provenance;
the four skipped tabs are empty/dead and listed in [`sheets-retired.md`](sheets-retired.md). Final report:
[`import-report.md`](import-report.md) (counts only, no addresses).

### PRD 26 — mailer / ledger

```
$ python tools/shadow_diff.py --all            # executed before PRD 30 deleted the tool
default: sheet_only=0 mongo_only=0 common=16
alumn: sheet_only=0 mongo_only=0 common=1
college/university/studentgroup: 0/0
consulting: 0/0 common=107
sponsor: 0/0 common=878
v1d/v1m: 0/0 common=128
venue: sheet_only=0 mongo_only=3 common=17    # 3 source-tab/alternate emails, allow-listed
volunteer: 0/0 common=2695
shadow diff: PASS
```

The 3 venue differences were allow-listed as `merged-duplicate` (source/alternate values preserved in
`attributes`); the allow-list lived in gitignored `migration/` to avoid committing addresses.

Canary (local SMTP debug server, `sgc_test` DB — no production address):
```
Run complete: {'selected': 1, 'sent': 1, 'failed': 0, 'skipped': 0, 'ambiguous': 0}
count 1  status sent  Message-ID header present (per-message id recorded)
DRY RUN — would email 0 recipient(s)
```

### PRD 27 — volunteer campaign

```
channels 26  priorities 1 26
statuses {'drafted': 7, 'sent': 5, 'skipped': 5, 'rejected': 2, 'posted': 7}

$ python volunteer_campaign/send_next.py --dry-run
[DRY RUN] would send to Seattle DevOps (meetup-seattledevops)
# old sheet row-order also selected meetup-seattledevops

$ python volunteer_campaign/reddit_post.py --dry-run
queue empty — no drafted Reddit channel with title+body
# the old logic also selected none: the only drafted Reddit row is the r/Seattle
# weekly-comment row, which reddit_post.py skips

$ git diff --stat volunteer_campaign/report_data.js
(no output — regenerated report_data.js is byte-identical)

$ python volunteer_campaign/nonprofit_engage.py --dry-run
→ to import: 16        # old algorithm baseline = 16
```

`grep -rn "gspread\|GOOGLE_SHEET_URL" --include=*.py volunteer_campaign/` → 0 hits. `logs/*_state.json` removed
after migrating their `last_send` values into `runs` (`meetup_send` 2026-09-10, `reddit_post` 2026-09-07).
Copy exports: 22 channels with copy; 26 channels have priorities 1..26.

### PRD 28 — consulting / sponsors / forms

```
firms 119  emails 107  status {'verified-published': 55, 'unconfirmed': 56, 'unverified': 8}
$ python FormFillerouter/main.py --dry-run
DRY RUN complete — 13 pending form(s), nothing written.
# after marking one submitted in sgc_test: 12 pending
# outreach channel=form: campaign sponsor-forms-2026, recipient only has a URL (no email address)
```

`Consulting/normalize.py --push` run twice produced an identical consulting-document hash; `--sheet` exits 2
with a deprecation warning and performs no write. `grep -rn "gspread\|GOOGLE_SHEET_URL\|spreadsheet"
Consulting/*.py FormFillerouter/*.py` → 0 hits.

### PRD 29 — venues

```
venues 80  phones 69  emails 19  distinct_emails 17
$ python Venues/venue_contacts.py push --dry-run
push: dry-run, nothing written (use --apply)
# --apply run twice → 80 venues, no deletions
$ python Venues/venue_contacts.py call-list
call-list: 69 venues with a phone (p1=7, p2=19, p3=43); 11 without a phone
```

A simulated human edit (`pipeline.stage=contacted`, `phones[0].status=verified`, a note) survived
`export → normalize → push --apply` (asserted again by `tests/test_venues.py`). Alternate/source phone and email
values that are not in the primary arrays remain preserved in `attributes` (and in `legacy`).
`grep -rn "gspread\|worksheet\|write_rows\|ws.clear" Venues/` → 0 hits.

### PRD 30 — cutover

```
$ python tools/migrate_sheets.py verify --snapshot migration/snapshots/2026-12-05T21-47-58Z
verify: PASS
$ python tools/export_sheets_archive.py --out archive/sheets-2026-12-05/
archived 24 tab(s) -> archive/sheets-2026-12-05
# archive: 24 tabs / 13,028 rows; SHA-256 per CSV
$ grep -rn "gspread" --include=*.py .
./tools/export_sheet_view.py:139:    from gspread import service_account as gs_service_account
# exactly one file
$ grep -rn "SGC_DATA_BACKEND\|GOOGLE_SHEET_URL\|OUTREACH_TRACKING_TAB\|VENUE_SHEET_URL" --include=*.py .
0 hits
$ SGC_DATA_BACKEND=sheets python GMailer/send_org_emails.py alumn --dry-run
warning: SGC_DATA_BACKEND=sheets is retired; running from MongoDB
DRY RUN — would email 1 recipient(s) ...
$ python tools/export_sheet_view.py --spreadsheet-id dummy --dry-run
README 4 / Organizations 7342 / People 268 / Outreach 3918 / Channels 26 / Forms 13 /
Suppressions 0 / Runs 24
dry-run: no spreadsheet written
```

`schema check` shows `action=error` on all nine collections, and a full re-import under strict validators succeeds:

```
$ python tools/migrate_sheets.py load --apply
applied: 11567 documents written/updated
per-collection: {'organizations': 7342, 'people': 268, 'outreach': 3918, 'channels': 26, 'forms': 13}
$ python tools/migrate_sheets.py verify
verify: PASS
```

`docs/mongo-migration/sheets-retired.md` records each spreadsheet, dropped tabs, archive, mirror status and
restore procedure.

## Deviations

1. **Restored PRDs 24–30.** Commit `75ef736` accidentally deleted every PRD while adding the execution prompt;
   they were restored from `c5691d7` before implementation.
2. **Spreadsheet IDs are 44 characters**, not the 36 asserted by PRD 25's manifest test. The test was corrected.
3. **Measured data differs from `01-current-state.md`** (data beats docs):
   - 13,028 data rows (13,027 + one blank row in the headerless `Volunteer/Tracking`; the tab is still skipped).
   - `Outreach Tracking` has 3,613 distinct emails, not 3,610; no ledger rows were collapsed.
   - People total 268 (245 `Alumn` + 23 unique `Alum`; all 128 volunteers were already in that union), not ~650.
   - Sponsor prospects merge to 707 organizations from 898 `Nonprofits` + 809 `Companies` rows by domain;
     the documented "≥898" was a row-count assumption, not a unique-entity count.
   - Venues are 80 documents; `Venues` primary values are 69 phones / 19 emails (17 distinct normalized).
     `phone_alt`/`email_alt` and the `Venue Sources` contact columns are preserved in `attributes` rather than
     inflating the canonical arrays.
   - Consulting `email_status` is stored on `attributes.email_status` for all 119 firms, which is how the
     55/56/8 distribution was preserved for rows without an email.
4. **Credentials:** the working URI used the existing lowercase `mongodb=` key; `SGC_MONGODB_URI` was not
   duplicated into `.env`. The config supports both and the legacy key is documented in `.env.example`.
5. **`SGC_DATA_BACKEND` retired.** Config always resolves `mongo`; the mailer still reads the variable and prints
   a retirement warning when it is set to `sheets`.
6. **Venue `push` defaults to dry-run** and writes only with `--apply` (PRD 29's safety model); `pull` is an alias
   for the Mongo → CSV `export`.
7. **Shadow allow-list location:** `migration/shadow_allowlist.txt` instead of `tools/shadow_allowlist.txt`, because
   the file contains addresses and the program forbids PII in git. The tool and its output were removed at PRD 30.
8. **`migrate_sheets.py snapshot` now rebuilds from `archive/sheets-*`** (no live Sheets client) so the PRD 30
   "gspread only in the exporter" gate holds. The final live snapshot was taken before that removal and is
   preserved in `migration/snapshots/2026-12-05T21-47-58Z`.
9. **Reddit queue is empty.** The only drafted Reddit channel is `r/Seattle`, whose copy is a weekly-comment post
   (`## Comment`); the old `reddit_post.py` skipped it too. No top-level Reddit post was queued.
10. **`runs.kind` includes `meetup_send` and `reddit_post`.** PRD 27 requires these last-run kinds; declaring them
    in PRD 24 avoided a schema change in a later PRD. No other enum/field/index was added after PRD 24.
11. **Validator follow-ups from the strict flip.** Imported phone sources were normalized from `irs-export` to
    the documented `manual`, and empty channel `metrics` keys are omitted (the schema's int fields are not
    nullable). These were data/transform fixes, not schema changes.
12. **Mirror creation is blocked by a Google permission** (see below); the exporter's projections and `--dry-run`
    were verified, but no spreadsheet was created and no Drive file was touched.
13. **No destructive operation was performed:** no `drop`/`delete_many` outside `sgc_test`, no sheet row deletion,
    no `ws.clear()` outside the mirror exporter, no Drive delete/trash/move.

## Human-gated blocker

`python tools/export_sheet_view.py --create "SGC Mirror (read-only)"` returns:

```
create failed: 403 {"error": {"code": 403, "message": "The caller does not have permission",
                              "status": "PERMISSION_DENIED"}}
```

The service account can read/write the seven existing spreadsheets but cannot create a new Google file; the
Drive API is disabled for its project and `spreadsheets.create` is also denied. Supply a pre-created empty
spreadsheet shared with `seattlegivecamp-1373-0bf9a18afc34.json` (Editor) and run:

```
python tools/export_sheet_view.py --spreadsheet-id <id>
```

Then record the URL in [`sheets-retired.md`](sheets-retired.md). This is the only PRD 30 gate not passing.

## Follow-ups (deliberately left)

1. **Create/share the mirror spreadsheet** (owner) and run the exporter; confirm the 8 tab row counts equal
   `python -m sgc.cli stats`.
2. **Archive/move the seven Drive files** to a Drive `Archive/` folder after the 30-day rollback window. This is a
   human action; the agent must not delete, trash or move them.
3. **`.env.*` profile retirement.** The GMailer profile files remain (required for the template/subject window);
   their sheet variables are commented out. Delete the files only after templates move to `campaigns.email_defaults`.
4. **15 orphan ledger addresses.** These are historical sends whose organizations were already deleted from the
   sheets. They are reported as a warning in `import-report.md`; review before any future campaign.
5. **Restore drill.** The CSVs and manifest were validated, and `migrate_sheets.py snapshot --archive ...` was run
   against the archive. The "create a test spreadsheet, import one CSV, delete it" drill was not executed because
   creating a spreadsheet requires the same blocked permission and deleting a Drive file is forbidden by the
   program rules.
6. **`runs` retention.** The audit log grows one document per run; add a retention/archival policy if needed.
7. **Reddit queue.** If a top-level Reddit post is still wanted, set `reddit-r-seattlewa`/another channel back to
   `drafted` with `copy.title`/`copy.body` (or add a new channel) and run `reddit_post.py --dry-run`.
8. **Historical docs.** `email_monitor/current_state.md` and the PRD texts still describe the pre-migration Sheets
   flow; they are marked historical/specification records rather than live instructions.

## Commits

```
c90d4d1 Restore Mongo PRDs 24-30 deleted by 75ef736
b8e9b0d PRD 24: sgc package, config, 9-collection schema, repo API, CLI, tests
799952f PRD 25: repeatable Sheets import with provenance and reconciliation
0ba9d85 PRD 26: mailer and email_monitor on the Mongo outreach ledger
75f0035 PRD 27: volunteer channel registry, Mongo queue, copy exports, reporting
7c015ab PRD 28: consulting, sponsor prospects and forms on MongoDB
3505c6e PRD 29: venue pipeline on MongoDB without sheet rewrites
b9b247a PRD 30: cutover, archive, legacy Sheets removal, read-only mirror exporter
8d1ecbd PRD 30: strict-validator fixes, final report and execution record
```
