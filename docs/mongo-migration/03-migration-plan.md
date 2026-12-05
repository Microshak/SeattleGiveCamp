# 03 — Migration plan

> How the seven spreadsheets become nine Mongo collections without losing a record, double-sending an
> email, or breaking a live campaign. Each phase is a standalone PRD that a separate agent can execute.

---

## 1. PRD map

| PRD | Title | Depends on | Effort | Risk | Value |
|---|---|---|---|---|---|
| **24** | `24-mongo-foundation.md` — package, config, schema, client, CLI, tests | — | 2–3 d | Low | Everything else is blocked on this |
| **25** | `25-mongo-etl-import.md` — snapshot, transform, load, reconcile 24 tabs | 24 | 3–4 d | Medium (data loss if wrong) | Data in Mongo; sheets still authoritative |
| **26** | `26-mailer-and-outreach-ledger.md` — GMailer + `email_monitor` on `outreach`/`suppressions` | 25 | 2–3 d | **High** (sends are irreversible) | Kills the double-send class; fixes bounce handling |
| **27** | `27-volunteer-campaign-mongo.md` — channels, copy, send queue, reporting | 25 | 2–3 d | Medium | Removes 8-writer contention on one tab |
| **28** | `28-consulting-sponsors-forms-mongo.md` — consulting firms, sponsors, forms | 25 | 2 d | Medium | Fixes destructive rewrites + overloaded column C |
| **29** | `29-venues-mongo.md` — venue pipeline + call list | 25 | 1–1.5 d | Low (program closed) | Deletes the `ws.clear()` pipeline |
| **30** | `30-cutover-and-sheets-retirement.md` — final delta, flip default, read-only export, archive, docs | 26–29 | 1.5–2 d | Medium | Sheets retired; this is the finish line |

**Total: ~14–18 dev-days.** PRDs 26–29 are independent of each other after 25 and can run in any order or in
parallel by different agents.

## 2. Sequencing and why

```
PRD 24 (foundation)
      │
      ▼
PRD 25 (import: sheets ──► Mongo, repeatable)
      │
      ├──────────────► PRD 27 (volunteer campaign)  ─┐
      ├──────────────► PRD 28 (consulting/sponsors) ─┤
      ├──────────────► PRD 29 (venues)              ─┤
      │                                              │
      └──────────────► PRD 26 (mailer + ledger)      │
                              │                      │
                              └──────────► PRD 30 (cutover) ◄─┘
```

- **24 first, always.** It owns the package layout, the config contract, `schema apply`, and the repo API.
  No other PRD may invent its own Mongo code.
- **25 second.** It is the only writer of `legacy` provenance and the only place data-quality decisions
  (duplicate collapse, headerless tabs, overloaded column C) are made. Pipelines read what 25 produced.
- **26 is the risky one.** Email is the one operation that cannot be undone. Its acceptance gate is a
  **shadow diff**: for every `.env.*` profile, compute the recipient set the old sheet path would produce and
  the set the Mongo path produces, and require zero unexplained differences before enabling sends.
- **27/28/29 are independent** and can be parallelised across agents. Each keeps a `--backend sheets` escape
  hatch until PRD 30 removes it.
- **30 last**, after the Sheets have been frozen; it re-runs the importer for the delta, verifies, flips the
  default, archives the spreadsheets as CSV, and deletes the `gspread` code paths.

## 3. The live-data problem

The sheets are **not frozen** during the migration. Between PRD 25 and PRD 30, Mike may add a row or flip a
status. Rules:

1. **The importer must be re-runnable.** Every load is an idempotent upsert keyed by `dedupe_key` /
   `event_key` / `channel_id` / `url_normalized`; running it twice must produce identical documents
   (`updated_at` excepted). PRD 25's acceptance test is literally "run it twice, diff the collections".
2. **Provenance, not replacement.** Re-import appends to `legacy` and never deletes a doc that exists only in
   Mongo. Deletions are only ever `--prune` with an explicit flag and a report.
3. **No writes back to Sheets before cutover.** During the migration window the sheets remain the human
   input surface; scripts write Mongo *and* the legacy sheet path (dual-write) only in PRDs 26–29 where the
   sheet is the current source for a human workflow. PRD 30 removes the sheet half.
4. **Freeze window.** PRD 30 starts with a written freeze: no sheet edits while the final delta import and
   reconciliation run (target: under 30 minutes).

## 4. Safety model

| Layer | Mechanism |
|---|---|
| Pre-flight | `.env` snapshot + `migration/snapshots/<utc>/` raw JSONL+CSV of **every tab** before any import (gitignored: contains PII) |
| Import safety | `--dry-run` (default) vs `--apply`; per-entity `--only`; `--limit`; `runs` doc per execution |
| Reconciliation | Per-tab expected vs actual counts; explicit tolerance list (e.g. "3,613 ledger rows → 3,610 events, 2 merged"); non-zero exit on unexplained delta |
| Send safety | Shadow diff (PRD 26), `--dry-run` retained, `DELAY_BETWEEN_EMAILS` unchanged, suppression check mandatory in the send loop |
| Rollback | No sheet is modified until PRD 30's archive step, so rollback for 25–29 = flip `SGC_DATA_BACKEND=sheets` and forget Mongo. Rollback for 30 = restore the CSV archive into a fresh spreadsheet |
| Blast radius | Each PRD touches a bounded file list; the mailer PRD is the only one that can contact a third party |

## 5. Verification strategy

| What | How | Where enforced |
|---|---|---|
| Normalizers | Unit tests: email/domain/name/phone/url/date tables incl. the 22 live alumni duplicates and the two misspelled schools | PRD 24 |
| Schema | `schema apply` twice (idempotent); validators accept a sample doc per collection | PRD 24 |
| Import fidelity | Per-tab count reconciliation + spot-check 25 random rows per tab against the snapshot; `CharityId` uniqueness 6,417/6,417; alumni 245+275 → N people with `legacy` pointing at both | PRD 25 |
| Contact correctness | For each campaign: `contacted_emails()` must equal the legacy ledger's column C (normalized), with duplicates explained | PRD 26 |
| Channel state | Snapshot the 26 channel statuses before/after; every status must map 1:1 and `priority` must preserve send order | PRD 27 |
| Forms | 13 forms + 19 mixed ledger rows routed by shape; `url_normalized` dedupe finds the 0 known dupes | PRD 28 |
| Venues | 80 venues, 69 phones, 19 emails preserved; no duplicated entity between the two source tabs | PRD 29 |
| Cutover | `grep -rn gspread` returns only the export tool; every script runs with `SGC_DATA_BACKEND=mongo`; export produces a read-only mirror | PRD 30 |

## 6. Risks

| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| Mongo credentials are not usable yet | **Certain today** (auth failed) | Blocks 24 | PRD 24 Phase 0 gate; the executing agent must stop and report rather than work around it |
| Duplicate send during the shadow-diff window | Medium | Reputational | Sends stay on the sheet path until the diff is clean; Mongo path runs `--dry-run` only |
| Losing a row that only exists in Sheets | Low | Data loss | Full snapshot before import; import is additive; `--prune` requires explicit flag |
| An agent "improves" the schema mid-flight | Medium | Rework | PRDs 26–29 must not add/rename collections or fields; schema changes go through PRD 24's `schema.py` + a new PRD |
| `SGC_DATA_BACKEND` left on `sheets` | Medium | Sheets never retired | PRD 30 acceptance: `grep` for the old env vars returns nothing outside the export tool |
| PII committed to git | Medium | Privacy | Snapshots/reports gitignored; PRD 25 asserts `git status` clean of `migration/` |
| Sheets API quota during a live campaign | Current | Sends stall | Post-migration the API is only used by the read-only exporter |

## 7. Out of scope

- Building an admin UI. Editing goes through `python -m sgc.cli …` and, if ever needed, a later UI PRD.
- Migrating `email_monitor/thread_store.db` (SQLite) or the Milvus knowledge base.
- Financial workbooks, donor/Vanguard data, Google Forms responses, GiveButter attribution data.
- Changing any outreach *copy* or campaign strategy. This program changes storage, not messaging.
- New campaigns (PRDs 12–21 remain independent; they gain a database instead of a new tab).

## 8. Definition of done

1. `python -m sgc.cli schema status` reports 9 collections, expected indexes, zero validator failures.
2. Every tab in the 7 spreadsheets has a row in a generated reconciliation report with `delta = 0` or a
   documented, explained exception.
3. No script imports `gspread` except `tools/export_sheet_view.py`.
4. `SGC_DATA_BACKEND` is removed (or defaults to `mongo` and `sheets` code is deleted).
5. A read-only Sheet export reproduces the current tabs for human review.
6. `docs/mongo-migration/sheets-retired.md` records, per spreadsheet, where its data lives now and what was
   deliberately dropped (dead tabs, `Sheet1`, headerless empty tabs).
7. The PRD index marks 24–30 ✅ and this directory's README links the reconciliation report.
