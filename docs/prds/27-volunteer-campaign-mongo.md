**SEATTLE GIVECAMP**

**Volunteer Channel Campaign on Mongo**

_Product Requirements Document_

Version 1.0 — Ready to execute

Author: Mike (Volunteer & Fundraising Lead)

| **Status** | **Version** | **Last Updated** | **Classification** |
| ---------- | ----------- | ---------------- | ------------------ |
| Ready      | 1.0         | 2026-12-05       | Internal           |

> **Depends on:** PRDs 24 and 25. **Blocks:** PRD 30.
> Targets the 14 scripts in `volunteer_campaign/` that read or write the `Volunteer Channels` tab.

# 1. Executive Summary

One spreadsheet tab — `Volunteer Channels`, 26 rows — is written by **eight** scripts through nine different
positional column writes, and is the send queue for two browser automations. The queue order *is* row order;
`send_next.py` posts the first `drafted` Meetup row, `reddit_post.py` the first `drafted` Reddit row. Copy lives
in the tab **and** in `outreach/<channel_id>.md`, and `reddit_post.py` posts the file, not the tab.

This PRD moves the registry to the `channels` collection: explicit `priority` instead of row order, one
authoritative `copy` field, a single status enum, and atomic status transitions that cannot double-post.

# 2. Background & Problem Statement

| Today | Consequence |
|---|---|
| 8 writers, 9 positional column writes, 5 duplicated `HEADERS` lists | Adding a column needs 5 synchronized edits; a human-added column is destroyed by `link_generator`'s header rewrite |
| Row order = queue order | Sorting or inserting a row silently reorders sends |
| `copy` in tab + `.md` file; `reddit_post` posts the file | Editing the sheet can have no effect; the file can go stale |
| `meetup_send.py` writes `"sent"` into column 8 (`posted_at`) | Latent corruption; the state machine never advanced |
| `copy_generator` identifies rows with `values.index(row)` | Two identical rows resolve to the same row number |
| `report_extract.py` hard-codes 7 spreadsheet ids + `r[6]` for status; 13 full-tab reads/run | Quota pressure (429s seen) |
| `nonprofit_engage`/`nonprofit_track` append to the *email* ledger | GiveButter invitations are indistinguishable from emails |

# 3. Goals & Success Metrics

| Goal | Metric |
|---|---|
| No Sheets in this package | `grep -rn gspread volunteer_campaign/` → 0 hits |
| Queue is deterministic | Same next channel as today for both Meetup and Reddit (verified before/after) |
| One copy source | 26 `.md` files regenerate byte-identically from `channels.copy` (excluding generated-at) |
| Reporting preserved | `report_data.js` is structurally identical and numerically equal to the current file |
| No double-post | Re-running a send script posts nothing; a crashed run marks `sent` (under-send) rather than risking a repeat |

# 4. Scope

**In:** `link_generator.py`, `copy_generator.py`, `send_next.py`, `reddit_post.py`, `meetup_fill.py`,
`meetup_send.py`, `meetup_pilot_send.py`, `meetup_finalize.py`, `meetup_strip_footer.py`,
`nonprofit_engage.py`, `nonprofit_track.py`, `report_extract.py`, `geekwire_submit.py`, `POSTING.md`,
`volunteer_campaign/.env` (remove sheet vars), plus one new CLI convenience command.

**Out:** `meetup_compose.py`, `meetup_discover.py`, `meetup_find_slugs.py` (Playwright-only, no Sheets),
`report.html` (it consumes `report_data.js` unchanged), Playwright/CDP plumbing, Telegram notifications,
the copy templates themselves.

# 5. Design

## 5.1 `channels` is the registry

- `link_generator.py` becomes the **seeder**: for each seed channel, `upsert` by `channel_id`
  (`channels.set_status`/a new repo helper `channels.upsert_seed(doc)` — implement as
  `update_one({channel_id}, {"$setOnInsert": {...}}, upsert=True)`), `priority` = 1..26 in seed order,
  `status:"new"`, `tracked_link` computed from `campaigns["volunteer-channels-2026"].signup_url` + UTM.
  It never overwrites an existing `tracked_link`, `copy`, or status.
- `status` must accept the live values (`drafted`, `sent`, `posted`, `skipped`, `rejected`) **and** the
  documented ones (`new`, `linked`, `ready`). Map legacy `linked` to `ready` only if it is ever seen (it is not
  present today — do not invent rows).
- `priority`: preserve current row order exactly (row 2 → 1, … row 27 → 26) so the queue does not change.

## 5.2 Copy is authoritative in Mongo; `.md` files are exports

- `channels.copy` = `{text, title, body, format, model, generated_at, source_file}`.
- `copy_generator.py` writes `copy.text` (+ title/body when the platform needs them) and sets
  `status:"drafted"` **only if** the current status is `new`/`linked` — never downgrade `sent`/`posted`.
  Skip channels whose `copy.text` is non-empty unless `--force`. Add `sent` and `posted` to the skip set
  (today `sent` is missing, so a sent row with cleared copy gets re-drafted).
- `reddit_post.py` posts `channels.copy.title` / `channels.copy.body` from Mongo. **No file read.**
- Add `python -m sgc.cli channel export-copy --channel-id <id> --out volunteer_campaign/outreach/<id>.md`
  (and `--all`) so the `.md` files can still be regenerated for review. `meetup_*` scripts stop writing `.md`
  unless called with `--export-md`.
- `meetup_send.py`, `meetup_finalize.py`, `meetup_strip_footer.py`, `meetup_fill.py`: replace column-F/`row[5]`
  writes with `channels.set_copy(...)`; replace the column-8 status write with
  `channels.set_status(..., "sent", posted_at=now)`. The `posted_at` corruption is thereby impossible.

## 5.3 Send queue with atomic claim

```python
# sgc/repo/channels.py addition (allowed: additive helper, no schema change)
claim_next(campaign_slug, platform) -> dict | None
# find_one_and_update(
#   {campaign_slug, platform, status: "drafted",
#    "copy.text": {"$nin": ["", None]}},
#   {"$set": {"status": "sent", "posted_at": now, "posted_by": "autopilot"}},
#   sort=[("priority", 1), ("_id", 1)], return_document=AFTER)
```

- **Claim before acting.** If the browser step fails, roll back with
  `channels.set_status(id, "drafted", skip_reason=f"autopilot failed: {err}")` and append a `notes` entry.
- If the process dies mid-send, the channel stays `sent`: we **under-send rather than double-post**, and the
  run report lists it so a human can re-queue with `python -m sgc.cli channel set-status <id> drafted`.
- `target_url` validation stays (`https://www.meetup.com/` for Meetup; subreddit regex for Reddit).
- Rate limiting: preserve `AUTOPOST_RATE_LIMIT_HOURS` (default 12); replace
  `logs/meetup_send_state.json` / `logs/reddit_send_state.json` with `runs.last_run("meetup_send")` /
  `runs.last_run("reddit_post")`. **No JSON state files remain.**

## 5.4 Nonprofit engagement stops writing to the email ledger

- `nonprofit_engage.py`: recipients = `organizations[kind=nonprofit]` with a valid email, minus
  `contacted_emails("nonprofits-2026")`, minus
  `{e["recipient"]["email_normalized"] for e in outreach.events("nonprofits-2026", channel="other")}`,
  minus suppressions and `do_not_contact`. Output CSV format unchanged (`Email Address,
  Email Subscription Status=true, Tags=nonprofit-2026`).
- `nonprofit_track.py`: write `outreach` events with `channel:"other"`, `status:"sent"`,
  `campaign_slug:"nonprofits-2026"`, `meta.note:"GiveButter Engage import"`, `actor:"mike"`, using
  `event_key = f"engage|{email_normalized}"` (idempotent across re-runs).

## 5.5 Reporting becomes aggregation

- `report_extract.py` reads only Mongo and writes the same `report_data.js` shape
  (`groups[]`, `channels[]`, `totals`, `generated_at`). Values:
  - source counts: `organizations.estimated_document_count()` filtered by kind; ledger counts by
    `outreach` `count_documents({campaign_slug, channel:"email"})`.
  - channel status: `channels` docs; a missing/blank status renders as `"new"` exactly as today.
- Keep `report.html` untouched. Keep the `report_extract.py` CLI and output path.
- This removes the 13 full-tab reads and the hard-coded spreadsheet ids; `report_extract.py` no longer has a
  service-account path.

## 5.6 `geekwire_submit.py`

Builds its tracked link from `channels["geekwire"].tracked_link` instead of a hard-coded URL (behaviour
otherwise unchanged; it still does not write `status`).

# 6. CLI additions (owned by this PRD)

```
python -m sgc.cli channel list [--status S] [--platform P]
python -m sgc.cli channel set-status <channel_id> <status> [--note TEXT]
python -m sgc.cli channel export-copy --all|--channel-id <id> [--out DIR]
python -m sgc.cli campaign list
```

`set-status` is the supported human replacement for editing column G.

# 7. Testing

| Test | Assertion |
|---|---|
| `test_channels_seed.py` | Seeding twice leaves 26 docs, `tracked_link` unchanged, `priority` 1..26 |
| `test_queue_order.py` | For the imported data, `claim_next(…, "meetup")` returns the same `channel_id` that the old row-order scan returned (assert against a captured fixture of the tab order) |
| `test_claim_atomic.py` | Two concurrent `claim_next` calls return one channel each; a failed send rolled back to `drafted` is claimable again |
| `test_copy_export.py` | `export-copy --all` writes 26 files whose body equals `copy.text` (modulo the generated header) |
| `test_report_parity.py` | Generated `report_data.js` equals the committed one for the imported snapshot (compare parsed JSON, ignore `generated_at`) |
| `test_no_sheets.py` | Importing every module in `volunteer_campaign/` raises if `gspread` is imported |

# 8. Acceptance Criteria

1. `python -m sgc.cli channel list` shows 26 channels with the 5 live statuses preserved
   (`drafted 7, sent 5, skipped 5, rejected 2, posted 7`) and `priority` 1..26.
2. `python volunteer_campaign/send_next.py --dry-run` (add the flag if missing) selects the same next Meetup
   channel as the sheet-based run did — recorded in the PR description.
3. `python volunteer_campaign/reddit_post.py --dry-run` selects the same next subreddit and the posted body
   equals `channels.copy.body`.
4. `python volunteer_campaign/report_extract.py` runs without a service account and produces a
   structurally identical `report_data.js`.
5. `python volunteer_campaign/nonprofit_engage.py` produces the same CSV row count (±0) as before the change
   for the imported snapshot.
6. `grep -rn "gspread\|GOOGLE_SHEET_URL" volunteer_campaign/` → 0 hits (excluding `.env.example` comments).
7. `ls logs/*_state.json` → the two files are gone; `sgc.cli query runs --where kind=meetup_send` shows the
   last run.
8. No `.md` file is read by any posting script: `grep -rn "outreach/.*\.md" volunteer_campaign/*.py` → only in
   the export path.

# 9. Risks

| Risk | Mitigation |
|---|---|
| Queue order changes because `priority` is seeded wrong | Acceptance #2 compares the selected channel before/after |
| A posting script reads a stale `.md` after the switch | Reddit/Meetup scripts are required to read Mongo only; the grep in acceptance #8 enforces it |
| Rollback leaves a channel `sent` that was never sent | Run report lists every channel claimed in that run; `channel set-status` restores it |
| `report_data.js` shape drifts and breaks `report.html` | Parity test compares parsed JSON |
| `copy_generator` overwrites a hand-edited copy | It skips non-empty `copy.text` unless `--force`, and never touches `sent`/`posted` rows |

# 10. Implementation Notes

- `send_next.py` and `reddit_post.py` share duplicated `load_state`/`interval_elapsed`/`telegram_notify`/
  `cdp_ready`/`launch_chrome`; extract them to `volunteer_campaign/_autopilot.py` while you are in there.
  Do not change their behaviour.
- Keep every script runnable from its own directory (add the PRD 24 path shim).
- `--dry-run` must exist on every writer and must write nothing to Mongo.
- `meetup_fill.py` holds organizer names/PII in `MEETUP_MAPPING`; leave it alone unless the channel doc
  already has a `notes` entry — do not migrate PII out of code in this PRD.
- Update `volunteer_campaign/POSTING.md`: statuses are now set via `sgc.cli channel set-status`, and the
  `.md` files are exports.
