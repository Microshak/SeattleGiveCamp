**SEATTLE GIVECAMP**

**Mongo Import: Sheets → Mongo, repeatable and reconciled**

_Product Requirements Document_

Version 1.0 — Ready to execute

Author: Mike (Volunteer & Fundraising Lead)

| **Status** | **Version** | **Last Updated** | **Classification** |
| ---------- | ----------- | ---------------- | ------------------ |
| Ready      | 1.0         | 2026-12-05       | Internal           |

> **Depends on:** PRD 24 (`sgc/` package, schema, repo). **Enables:** PRDs 26–30.
> **Read first:** [`02-target-schema.md`](../../docs/mongo-migration/02-target-schema.md) §3–§5 and
> [`01-current-state.md`](../../docs/mongo-migration/01-current-state.md) §1–§4.
> **This PRD never writes to Google Sheets.** It reads, snapshots, and loads.

# 1. Executive Summary

All seven spreadsheets are imported once into the nine collections from PRD 24 — with every source row's
provenance recorded, every duplicate explained, and a reconciliation report that proves nothing was lost.
The import is **repeatable**: it will be run again after PRD 30's freeze to pick up the delta, so it must be
idempotent, additive, and safe to interrupt.

The hard part is not moving rows; it is that the 24 tabs disagree about their own schema. `Companies` has no
header and reversed columns. `Tracking` means three different things in six places. `Venues` and
`Venue Sources` are the same 80 entities split across two tabs. 267 alumni ledger rows cover 245 people. The
importer is where all of that gets reconciled, once, in code that can be reviewed and re-run.

# 2. Background & Problem Statement

Measured 2026-12-05 (see `01-current-state.md`): 7 spreadsheets, 24 tabs (20 with data), 13,027 data rows.
Failure modes the importer must not carry forward:

- No stable identity anywhere except `CharityId` (unused by any script).
- Column C is an email in five tabs, a URL in one, and labelled `Notes` in its own header.
- Destructive `ws.clear()` rewrites collide with `delete_rows` bounce cleanup, so a bounce-deleted org can be
  resurrected from a stale local CSV and a human edit outside a whitelist is silently destroyed.
- 267 alumni ledger rows for 245 people proves duplicate sends already happen.
- `Volunteer/Tracking` has **no header row** and 0 rows: the next append lands in row 1 and is then skipped as
  a header, guaranteeing a full re-send.

# 3. Goals & Success Metrics

| Goal | Metric |
|---|---|
| Nothing lost | 100% of importable source rows map to exactly one Mongo document, proven by `legacy` provenance coverage |
| Nothing invented | Zero documents exist that cannot be traced to a source row, a campaign seed, or a settings seed |
| Re-runnable | `load --apply` twice in a row → identical document counts and identical content hashes (envelope fields excepted) |
| Duplicates explained | Every merged group is listed in the report with the rows folded and the rule used |
| Auditable | One `runs` document per execution with counts, and a markdown report with PASS/FAIL per tab |

# 4. Scope

**In:** `tools/manifest.py`, `tools/migrate_sheets.py`, snapshot/report output, `.gitignore` additions,
`docs/mongo-migration/import-report.md` (aggregate summary, no email addresses).

**Out:** changing any consumer script (PRDs 26–29), deleting or writing sheets, sending email, a generic ETL
framework, reconciling the local CSVs in `Venues/data/` or `Consulting/data/` (they are inputs to the
scrapers, not sources of truth — do not import them).

# 5. Non-negotiable rules

1. **Snapshot before load.** `snapshot` writes raw JSONL (`{sheet_id, tab, header, rows}`) plus one CSV per
   tab under `migration/snapshots/<UTC>/`. Never load from live Sheets without a snapshot for that run.
2. **Additive only.** The importer creates and upserts. It never deletes a document; the only delete-like
   behaviours are `--prune` (which marks `variables.orphaned_at` and requires an explicit flag + report) and
   `schema drop` in tests. No document is removed because a sheet row disappeared.
3. **Provenance on every write.** Each document produced from a tab appends
   `legacy: {sheet_id, tab, row, key}` where `row` is the 1-based sheet row. Re-imports must not duplicate
   `legacy` entries (dedupe on the tuple).
4. **No PII in git.** `migration/` is gitignored. Only the aggregate summary (counts, no addresses) is
   committed to `docs/mongo-migration/import-report.md`.
5. **Dry-run is the default.** `load` prints the plan and writes nothing unless `--apply`.
6. **Deterministic order.** Tabs are processed in manifest order; within a tab, row order is preserved and
   recorded in `outreach.sequence` (`null` is not allowed for imported legacy events).
7. **One execution = one `runs` doc** (`kind="sheet_import"`), finished with `status` and `counts` even on
   failure (use `try/finally`).

# 6. Deliverables

## 6.1 `tools/manifest.py`

A module (not YAML — avoids a new dependency) exporting `SHEETS` and `TABS`, both plain dataclasses:

```python
SPREADSHEETS = {
  "charities": "1R9abQ2pbaiypiI3tnsqcdT05F4kk9p79hmaVC9meRGA",
  "sponsors":  "1B4YouiAPKy_kRUdYctpPk7zKpdURdoSncXSNjIFc0",
  "alumni":    "14ydq_hhb1zivbkfWn4koSA5CwGlLpPmKNsqB51ITk8A",
  "volunteers":"1N-O4aNEIrv2louiTeEOaSEkGiKGOcxezONqDzLBdU3c",
  "channels":  "1z0Xck2Ux51zLFzfAj7BAtKVYVAX_s67lCXKeIl9p5Hk",
  "groups":    "15VaS7JSNN8p8eOI98eBPShnQHVWA4cB4lc-xuX1ZiO4",
  "colleges":  "16zH7bcmosd1dCum3_kiojb4ovOfr9NjcBfmNsDH7-dk",
}

@dataclass(frozen=True)
class TabSpec:
    sheet: str            # key into SPREADSHEETS
    tab: str              # exact tab title
    entity: str           # organizations | people | outreach | channels | forms
    kind: str | None      # organizations.kind / people role
    campaign_slug: str | None
    header_mode: str      # "present" | "absent" | "any"
    required_headers: tuple[str, ...] = ()
    skip: str | None = None   # reason when intentionally not imported
```

The manifest must encode the full table in §7 and raise at import time if a spreadsheet id is empty (so the
importer fails loudly rather than silently importing nothing).

## 6.2 `tools/migrate_sheets.py`

```
python tools/migrate_sheets.py snapshot [--sheet KEY] [--tab NAME] [--out DIR]
python tools/migrate_sheets.py load     [--entity ENTITY] [--apply] [--limit N] [--prune]
python tools/migrate_sheets.py verify   [--out DIR]
python tools/migrate_sheets.py all      [--apply]
```

- Uses `sgc.config` for the service-account path (`SERVICE_ACCOUNT_FILE`, resolved against `GMailer/`) and
  `sgc.*` for all Mongo access. It may use `gspread` for reading — this is the **only** new file allowed to.
- Reading: one `get_all_values()` per tab per run, one client for the whole run, `time.sleep(1)` between tabs,
  and retry-with-backoff on `gspread.exceptions.APIError` containing `429`
  (20 s → 40 s → 80 s → 160 s, then fail the run with the tab name).
- Writing: `bulk_write([UpdateOne(..., upsert=True)], ordered=False)` in chunks of 500, with the unique key as
  the filter. Merge groups in Python **before** writing so a batch never contains two docs with the same key.

## 6.3 Outputs

```
migration/snapshots/2026-12-05T19-21-00Z/charities__Filtered Charities.jsonl
                                              charities__Filtered Charities.csv
                                              ...
migration/reports/2026-12-05T19-40-00Z/reconciliation.md
                                              orphans.csv          # ledger emails with no source org
                                              duplicates.csv       # merged groups
```

# 7. Manifest and per-tab transforms

Campaign seeds to create first (if absent): `nonprofits-2026`, `consulting-2026`, `venue-2026`,
`sponsors-2026`, `alumni-2026`, `volunteer-2026`, `university-2026`, `college-2026`,
`student-groups-2026`, `volunteer-channels-2026`, `sponsor-forms-2026`. Populate `name`, `kind`, `year`,
`status` per `02-target-schema.md §3.1`; leave `sender`/`email_defaults` for PRD 26 to fill from the
`.env.*` files.

| Sheet | Tab | Entity | Key / merge rule | Special handling |
|---|---|---|---|---|
| charities | `Filtered Charities` | organizations / `nonprofit` | `attributes.charity_id` (unique 6,417) | `Status`→`attributes.irs_status`; `FederalTaxExemptText`→`attributes.tax_exempt`; map the three address blocks (`Legal*`, `Entity*`, `Mailing*`) into `address` from **Entity** + keep all three raw under `attributes.addresses`; `Purpose`→`attributes.purpose`; duplicate emails are **kept as separate orgs** and tagged `["duplicate-email"]` (they are different charities sharing an info@ inbox) |
| charities | `Outreach Tracking` | outreach / `email` | `legacy_event_key("nonprofits-2026","email",email)` | `[charity,"Mike",email]`; `at: null`; `sequence` = row−1; `actor:"import"`; `status:"sent"`; collapse duplicates with `repeat_count` and `merged_legacy` |
| charities | `Consulting Companies` | organizations / `consulting_firm` | `domain_normalized`, else `name_normalized` | `email`→`emails[0]` with `email_status`; `send_status` is empty everywhere → **do not** create outreach events; `tracked_link` kept on `attributes.tracked_link`; `notes` → `notes[]`; `services`→`attributes.services` |
| charities | `Consulting Tracking` | — | — | `skip="empty"` (0 rows), still logged |
| charities | `Venue Sources` | organizations / `venue` | `name_normalized`+`city` | discovery fields → `attributes.discovery = {status, found, last_run, source_url, url_status, url_source, url_candidates}`; `phone`/`email` → `phones[]`/`emails[]` when present |
| charities | `Venues` | organizations / `venue` | **merge into the same doc as `Venue Sources` by exact `Name`** | `phone*`→`phones[]` (`phone_label`→`label`, `phone_status`→`phones[].source` + `phones[].status`); `Email`→`emails[0]`, `email_status` mapped; `call_status`→`pipeline.stage` (`new`→`new`); `call_outcome`/`call_date` → one `outreach` event `channel:"phone_call"`, `status:"sent"`, `meta.outcome`, `at`; `send_status` **dropped** (derived from the ledger); `priority`→`pipeline.priority` (int); `clicks`/`tracked_link`/`source_url`→`attributes` |
| charities | `Venue Tracking` | — | — | `skip="empty"` |
| sponsors | `Nonprofits` | organizations / `sponsor_prospect` | `domain_normalized` from the email's domain else `name_normalized` | **These are companies.** Set `attributes.legacy_label:"Nonprofits"` so the inversion is auditable |
| sponsors | `Companies` | organizations / `sponsor_prospect` | same, merges into the 898 | **`header_mode="absent"`**: row 1 is data; columns are `(website, name)` — read pos `0`→website, `1`→name; skip rows whose "website" is not URL-shaped and log them |
| sponsors | `Tracking` | outreach **or** forms | per-value routing | Values containing `@` → outreach (`sponsors-2026`, email); values starting with `http` → `forms` doc with `status:"submitted"` + one attempt. Today all 19 rows are emails. Report the routing counts. |
| sponsors | `Forms` | forms / — | `url_normalized` | `(Company, URL)`; `url_normalized` must strip tracking params; duplicates are **an error** (raise, do not silently merge) |
| alumni | `Alumn` | people / role `alumni` | `normalize_email` first email | Merge with `Volunteer/Alum` by email |
| alumni | `Tracking` | outreach (`alumni-2026`) | `legacy_event_key("alumni-2026","email",email)` | 267 rows → 267 docs (no duplicate addresses in the data); the 22 addresses that have no matching person in `Alumn` show up in `orphans.csv` |
| volunteers | `Volunteer` | people / role `volunteer` | `normalize_email` | `When`/`Phone`/`Comment` are 100% empty → omit, do not create null fields |
| volunteers | `Tracking` | — | — | **`skip="headerless-empty"`**; emit a warning line: this tab is the double-send trap and its absence is expected |
| volunteers | `Alum` | people / role `alumni` | merge by email into `Alumn` | Keep both `legacy` entries; union of 245 + 275 rows, 7 internal duplicate emails collapse |
| channels | `Volunteer Channels` | channels | `channel_id` | `priority` = row order (1..26); `clicks_signups`→`metrics.signups` (`"0"`→`0`); `posted_at` parsed to datetime; `notes`→`notes[]`; copy→`copy.text` with `source_file` pointing at `volunteer_campaign/outreach/<channel_id>.md` when it exists |
| channels | `University Career Centers` | organizations / `college` | `normalize_email` | `attributes.school` = leading token before ` —` |
| channels | `University Tracking` | outreach (`university-2026`) | `legacy_event_key(…)` | |
| channels | `Sheet1` | — | — | `skip="empty"` |
| groups | `Group` | organizations / `student_group` | `normalize_email` | `School` kept raw + `tags:["school-typo"]` when it is one of the known misspellings (`Belevue College`, `Lake Washtington…`); `LinkedIn`→`social.linkedin` |
| groups | `Tracking` | outreach (`student-groups-2026`) | `legacy_event_key(…)` | |
| colleges | `College` | organizations / `college` | `normalize_email` | |
| colleges | `Tracking` | outreach (`college-2026`) | `legacy_event_key(…)` | |

**Settings seeds** (create if absent, from existing repo data — do not invent values):
`settings["filters"]` = the stop-word list in `GMailer/send_org_emails.py` + `filter_mode:"true"`;
`settings["utm"]` = `{campaign:"volunteer2026", signup_url:"https://givebutter.com/WlAKAi"}`;
`settings["event"]` = the fields present in `FormFillerouter/givecamp_profile.yaml` (name, year, dates, venue,
city) — copy only what is there.

**People merge rule:** a person is the union of rows sharing a normalized email. The display name comes from
the first row in manifest order; every contributing row is recorded in `legacy`. Roles are unioned. Two
different people sharing an email (rare) collapse to one person and are listed in `duplicates.csv`.

**Organizations merge rule:** `dedupe_key = org_dedupe_key(kind, name, domain, city)`; two rows with the same
key merge, unioning `emails`/`phones`/`tags`/`legacy`, keeping the first-seen display name. Every merge is
listed in `duplicates.csv` with `(key, rows, chosen_name)`.

# 8. Reconciliation (`verify`)

`verify` is what makes this PRD done. It re-reads the snapshot (not the live sheet) and the database, then
produces `reconciliation.md` with **PASS/FAIL per tab**:

| Check | Rule |
|---|---|
| Provenance coverage | For every tab with `skip is None`: `count(distinct legacy rows for that tab in Mongo) == rows_read` (minus rows explicitly rejected, which must be listed individually) |
| No duplicate provenance | No `(sheet_id, tab, row)` tuple maps to two collections |
| Unique keys | Inserting a probe duplicate for each collection's unique index fails (checked with a `find`, not a write) |
| Nonprofit integrity | `attributes.charity_id` distinct count == `Filtered Charities` row count |
| Ledger integrity | Every imported `outreach` doc has `campaign_slug` pointing at an existing campaign, and `recipient.email_normalized` equal to its source email normalized |
| Orphans | Ledger emails with no matching org/person are reported in `orphans.csv` (expected: emails deleted by past bounce cleanup) with a count; **this is a warning, not a failure** |
| Duplicates | Every merge is in `duplicates.csv`; the file's row count equals the sum of `merged_from` entries |
| Counts | Per-collection totals printed, plus the derived totals below |

Expected totals (derive from source counts, do not hard-code):

```
organizations = 6,417 (nonprofit) + 119 (consulting) + 80 (venue) + merged sponsors (≥ 898, ≤ 1,707)
              + 6 (college) + 6 (career centers) + 7 (student groups)
people        = |Alumn ∪ Alum ∪ Volunteer|   (520 + 128 rows before merge)
outreach      = 3,610 (charities, collapsed from 3,613) + 267 (alumni) + 19 (sponsors)
              + 6 + 6 + 7 (tracking tabs) + calls-from-venues
channels      = 26
forms         = 13 (+ any URL-shaped rows found in sponsors/Tracking)
suppressions  = 0   (historical bounces were deleted, not recorded — say so in the report)
```

Exit codes: `0` all PASS, `1` any FAIL, `2` connection/config error. A FAIL must print the tab and the delta.

# 9. Testing

| Test | Assertion |
|---|---|
| `test_manifest.py` | Every spreadsheet id is non-empty and 36 chars; every tab in `01-current-state.md §1` appears exactly once (either importable or skipped with a reason) |
| `test_transform.py` | Golden fixtures (10–20 rows per tab, checked into `tests/fixtures/` with **fake** emails) covering: headerless `Companies`, mixed `Tracking` routing, `Venues`↔`Venue Sources` merge, 267→245 alumni collapse, `"0"`→0, both datetime formats, `phone_status` vocabulary |
| `test_load_idempotent.py` | Load the fixture twice into `sgc_test`; assert identical counts and identical docs (envelope fields masked) |
| `test_verify.py` | A deliberately injected orphan produces a warning, not a failure; a missing provenance row produces FAIL |

# 10. Acceptance Criteria

1. `python tools/migrate_sheets.py snapshot` produces one JSONL + CSV per manifest tab and exits 0.
2. `python tools/migrate_sheets.py load` (dry-run) prints a per-tab plan with row counts and writes nothing.
3. `python tools/migrate_sheets.py load --apply` then `verify` → exit 0, every tab PASS.
4. Running `load --apply` + `verify` a second time → identical counts, exit 0.
5. `python -m sgc.cli stats` matches the report's per-collection totals exactly.
6. The 26 channel statuses and the 80/80 venue rows are visible with `sgc.cli query`; spot-check 3 random rows
   per tab against the snapshot and confirm field-for-field equality.
7. `git status` shows `migration/` untracked/ignored and no `.env` change.
8. `docs/mongo-migration/import-report.md` exists with the aggregate table and **no email addresses**
   (`grep -E "@" docs/mongo-migration/import-report.md` → empty).

# 11. Risks

| Risk | Mitigation |
|---|---|
| Sheets change during the run | Snapshot then load from the snapshot; `verify` reads the snapshot, so a mid-run edit cannot produce a false PASS |
| A merge rule is wrong and two real entities collapse | Merges are listed in `duplicates.csv`; the PRD requires a human-readable count before the agent proceeds; splits can be fixed by adding a distinct `dedupe_key` input and re-running |
| Bulk upsert hits `E11000` | Pre-merge in Python; if it still occurs, fail the run with the offending key |
| 429 quota mid-import | Backoff per §6.2; the snapshot makes the run resumable without re-reading |
| `CharityId` is not actually unique in the export | `verify` fails; report the duplicate ids and stop (do not silently pick one) |
| Someone runs `load --prune` accidentally | `--prune` requires the literal flag `--prune --yes` and marks `orphaned_at` instead of deleting |

# 12. Implementation Notes

- Parse `header_mode="absent"` by synthesising the header from the manifest (`("website","name")`) — do not
  special-case row 1 in the transform.
- Use `sgc.normalize.parse_datetime` for every date; keep the raw string under `legacy` if parsing fails and
  list it in the report.
- Store unknown/extra columns in `attributes.legacy_extra` rather than dropping them silently; that is how we
  discover columns nobody documented.
- Never write `""` for an empty cell: omit the field (Mongo has no empty string semantics to preserve).
- Emit progress to stderr (`tab 7/16, rows 6417, written 6417, merged 120`) so a long run is observable.
- Keep the transform functions pure and fixture-testable: `transform_<tab>(rows, spec) -> list[dict]`.
