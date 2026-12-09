# Execution prompt — hand this to a fresh coding agent

Copy everything between the rules below into a new agent session started in
`/home/microshak/Source/SeattleGiveCamp`.

---

You are taking over the **MongoDB migration for Seattle GiveCamp** and you are expected to drive it to
completion autonomously. Another agent already did the analysis, the target schema design, and the PRDs. Your
job is execution, not redesign. Work the PRDs in order, verify each one with the commands they specify, and
commit after each. Do not ask for approval on decisions the docs already make; make a reasonable call, record
it, and keep moving.

## Read first (in this order, before writing any code)

1. `docs/mongo-migration/README.md` — ground rules of the program
2. `docs/mongo-migration/01-current-state.md` — measured inventory of all 7 spreadsheets / 24 tabs
3. `docs/mongo-migration/02-target-schema.md` — the 9 collections, fields, indexes, sheet→collection mapping
4. `docs/mongo-migration/03-migration-plan.md` — phasing, safety model, verification gates
5. `archive/prds-2025-mongo/24-mongo-foundation.md` … `archive/prds-2025-mongo/30-cutover-and-sheets-retirement.md`

Read every PRD's acceptance criteria before starting its code. If two docs conflict: **PRD 24 wins for code
shape** (`sgc/` package, config, repo API), **PRD 25 wins for data mapping** (the per-tab manifest), and
`02-target-schema.md` wins for field names and indexes.

## Ground rules (non-negotiable)

- **MongoDB is the destination and becomes the source of truth.** Database name `sgc`; Google Sheets ends as a
  read-only mirror only.
- **PRD 24 first.** It is the only PRD allowed to define collections, fields, indexes or validators. Later PRDs
  may add repository *helpers* only — no schema changes.
- **Nothing destructive.** No `drop`/`delete_many`/`truncate` outside a `*_test` database, no deleting spreadsheet
  rows, no `ws.clear()` except the read-only mirror exporter, and never delete/trash/move Google Drive files.
- **No PII in git.** `migration/` and `archive/` must be gitignored. Committed reports contain counts, never
  email addresses. Never commit `.env`, `*.json` service-account keys, or snapshots.
- **No real email until the safety gate passes.** PRD 26 requires a 0/0 shadow diff for all profiles and a
  `--limit 1` canary to an address the team controls. For automated tests use a local SMTP debug server
  (`python -m smtpd -n -c DebuggingServer localhost:1025`) or a single test campaign — never the production list.
- **Secrets never printed.** Use the redaction helper from `sgc/config.py`; grep your own output before pasting
  any command transcript.
- **Backwards compatible until the end.** Keep `--dry-run` on every writer, keep `tools/migrate_sheets.py`
  (it is the recovery path), and do not remove the `--backend sheets` escape hatches before PRD 30.
- **Environment:** use `.venv/bin/python` (3.10.12) for everything. `pymongo` 4.18.3 and `gspread` 6.2.1 are
  already installed; add any new dependency to a root `requirements.txt` (PRD 24) rather than installing
  globally. The Google service account is `GMailer/seattlegivecamp-1373-0bf9a18afc34.json` (untracked, has
  Editor on all 7 spreadsheets). Sheets quota is ~60 reads/min — back off on 429.
- **Git:** one commit per PRD, message `PRD NN: <what landed>`. Run `git status` before every commit; never
  stage `.env`, `*.json` keys, `migration/` or `archive/`. Do not push and do not rewrite history.

## Execution order and gates

Move to the next step only when the gate command passes. Paste real output — not prose — into your report.

| Step | Gate |
|---|---|
| PRD 24 | `python -m sgc.cli ping` exit 0 · `schema apply` twice is a no-op · `schema check` ok · `pytest tests/ -q` green |
| PRD 25 | `migrate_sheets.py snapshot` → `load --apply` → `verify` exit 0, all 24 tabs PASS · run the import **twice** with identical counts · 100% provenance coverage |
| PRD 26 | `tools/shadow_diff.py --all` exits 0 (0 sheet-only, 0 mongo-only, or allow-listed) · one canary send produces exactly one ledger doc with a Message-ID · re-run selects 0 recipients |
| PRD 27 | 26 channels with the 5 live statuses preserved and `priority` 1..26 · `claim_next` returns the same next channel as the old row-order logic · `report_data.js` structurally identical |
| PRD 28 | 119 consulting firms, **107 with email**, status distribution unchanged after two `push` runs · 13 pending forms · one form submission dedupes |
| PRD 29 | 80 venues, 69 phones, 19 emails · human edits (`pipeline.stage`, `phones[].status`, notes) survive a full `export → normalize → push --apply` cycle |
| PRD 30 | `grep -rn gspread --include=*.py .` → only `tools/export_sheet_view.py` · `grep -rn "SGC_DATA_BACKEND\|GOOGLE_SHEET_URL"` → 0 · archive CSVs + mirror spreadsheet built · docs updated |

## Autonomy rules

- **Decide, don't ask.** Where a PRD leaves a detail open, choose the option most consistent with the rest of
  the docs, write it down in a `## Deviations` section of your final report, and move on.
- **Data beats docs.** If a tab's actual shape or row count differs from `01-current-state.md`, adapt the
  importer to preserve the data and report the delta. Never drop data to make a count match.
- **Fix forward.** Failing test → fix it or add a better one. You may add tests anywhere.
- **Parallelise where allowed.** PRDs 26–29 are independent after 25. If one is blocked, start another and
  come back.
- **Timebox.** If a step exceeds roughly two hours of work, record the blocker, switch to an independent step,
  and return later. Do not idle waiting for a human.
- **Prove it.** Every gate must be an executed command. Re-read the PRD's acceptance list before declaring done.

## When you may stop and ask

Only for these, and include evidence (command + exact output), what you tried, and 2–3 options:

1. **Atlas credentials still fail** after PRD 24 Phase 0 (wrong password, no user, no DDL permission) and you
   cannot create the user. → In that case, first complete everything that does not need a live database
   (package code, schema definitions, transforms, fixtures, unit tests, `--dry-run` paths), mark those commits
   `PRD NN: ... (unverified — DB blocked)`, then report. **Do not substitute a local database or invent
   credentials.**
2. Proceeding would require **destroying data** or a destructive sheet/Drive operation.
3. The only way to test something is a **real outbound send** to the production list.
4. A permission or account is missing that only the owner can grant (Atlas, Google, SMTP).

Otherwise: keep going until PRD 30's definition of done is met, then report.

## Final deliverable

A report containing: per-PRD gate output, `docs/mongo-migration/import-report.md` (counts only) and
`sheets-retired.md`, the PRD index marked ✅, a `## Deviations` section, and a `## Follow-ups` list (things you
deliberately left, e.g. the `.env.*` profile retirement window). Commit the docs; do not push.
