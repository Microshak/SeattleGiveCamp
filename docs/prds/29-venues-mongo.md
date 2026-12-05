**SEATTLE GIVECAMP**

**Venue Pipeline on Mongo**

_Product Requirements Document_

Version 1.0 — Ready to execute

Author: Mike (Volunteer & Fundraising Lead)

| **Status** | **Version** | **Last Updated** | **Classification** |
| ---------- | ----------- | ---------------- | ------------------ |
| Ready      | 1.0         | 2026-12-05       | Internal           |

> **Depends on:** PRDs 24 and 25. **Blocks:** PRD 30.
> Targets: `Venues/venue_contacts.py`, `Venues/README.md`, `Venues/call_list.md` (generated).
> **The venue program is closed** (PRD 22/23 marked ✅ 2026-09-25 — a venue was secured). This PRD exists so
> the last `ws.clear()` pipeline is deleted and the data stays usable, not because anyone is calling venues now.

# 1. Executive Summary

`Venues/venue_contacts.py` is the most destructive script in the repo: every `pull`, `resolve-urls` and `push`
does `ws.clear()` and rewrites the whole 80×25 `Venues` grid from a local CSV. Its human-column whitelist
covers `best_time`, `call_status`, `call_outcome`, `call_date`, `send_status` — but **not `phone_status`**,
which the README explicitly tells Mike to hand-verify. And `push` rewrites `Venue Sources` too, so any row Mike
added to the tab is lost.

This PRD replaces the two-tab round-trip with `organizations[kind=venue]`: the scraper writes only the fields it
owns (`attributes.discovery`, `phones`, `emails`), humans own `pipeline` and `notes`, and no document is ever
cleared.

# 2. Background & Problem Statement

| Today | Consequence |
|---|---|
| `read_tab()` → local CSV → transform → `write_rows()` (`ws.clear()` + full rewrite) | Human edits outside the whitelist are destroyed every push |
| `phone_status` not in `HUMAN_COLS` | Hand-verified `verified`/`bad` values are reverted to `regex` |
| `note_status`/`notes` machine-owned | Notes are overwritten from the CSV |
| `push` rewrites `Venue Sources` from `sources.csv` | Rows added in the sheet since the last `pull` are lost |
| Two tabs hold the same 80 entities | Merge by exact `Name` string; a rename splits the record |
| `send_status` column | Never written by anything; the documented "prevents double-emailing" is false |
| `call_status`/`call_outcome`/`call_date` | 100% empty — the call campaign never ran; stored as columns with no history |
| Any read failure silently falls back to stale local CSVs | A failed pull looks like an empty sheet |

# 3. Goals & Success Metrics

| Goal | Metric |
|---|---|
| Never clear | No code path may delete or bulk-replace a venue document |
| Human values survive | A `pipeline.stage` / `notes` / `phones[].status` edit made directly in Mongo survives a full `pull → scrape → normalize → push` cycle |
| One entity | 80 venue docs, not 160 rows across two tabs; `Venue Sources` and `Venues` no longer exist as separate concepts |
| Same outputs | `Venues/data/venues.csv`, `call_list.csv` and `call_list.md` regenerate with the same 80/69/19 counts |

# 4. Scope

**In:** `Venues/venue_contacts.py` (sheet functions only), `Venues/README.md`, the four generated CSVs in
`Venues/data/` (they become **exports**, not sources of truth).

**Out:** the scraping/extraction algorithms (`step_scrape`, `step_normalize`, SearXNG, browser fallback),
`Venues/data/venues_seed.csv` (stays the seed input), `Venues/call_script.md`, `Venues/searxng/`.

# 5. Design

## 5.1 Entity shape

`organizations[kind="venue"]` (already imported by PRD 25):

```
attributes.discovery = {status, found, last_run, source_url, url_status, url_source, url_candidates}
attributes.venue     = {category, priority, tracked_link}
phones[]  = {e164, raw, label, source: regex|llm|search-snippet|manual, status: new|verified|bad}
emails[]  = {address, address_normalized, label, status, source}
pipeline  = {stage, owner, next_action_at, best_time}
notes[]   = {text, at, by, source}
```

Field ownership is explicit and enforced in code by only writing the owned subset:

| Owner | Fields |
|---|---|
| Scraper (`venue_contacts.py`) | `attributes.discovery`, `phones` (merge by `e164`, never overwrite `status:"verified"`), `emails` (merge by `address_normalized`), `attributes.venue.url_*` |
| Human (`sgc.cli`) | `pipeline.*`, `notes`, `phones[].status`, `emails[].status`, `tags` |

## 5.2 Command changes

| Command | Before | After |
|---|---|---|
| `pull` | sheet → `data/sources.csv` | **`export`**: Mongo → `data/sources.csv` (+ `venues.csv`); `pull` kept as an alias that warns |
| `resolve-urls` | reads sheet, writes sheet | reads Mongo, writes Mongo (`attributes.discovery`) |
| `scrape` | reads `sources.csv`, writes `venues_contacts.csv` | unchanged |
| `normalize` | reads CSV, writes `venues.csv` | unchanged |
| `push` | `ws.clear()` + full rewrite of both tabs | upsert each venue from `venues.csv`: create if new, else merge the scraper-owned fields only; never touch human fields; `runs` doc kind `venue_push` |
| `call-list` | sheet → markdown/csv | Mongo → `call_list.md` + `data/call_list.csv` |

- `push` must **never** delete a venue that is missing from the CSV. If a seed row disappears, log it in the run
  report as `missing_from_csv` and leave the document alone.
- `open_spreadsheet()`, `read_tab()`, `write_rows()`, `ensure_tab()`, `HUMAN_COLS`, `SHEET_HEADERS`,
  `SOURCE_HEADERS` are deleted, not left unused.
- Phone/email merge rules: same `e164` → keep existing `status` unless it is `new` and the scraper found a
  verified source; same `address_normalized` → keep existing `status:"bounced"`/`"invalid"` forever.
- The old `phone_status` vocabulary maps as: `regex`→`{source:"regex", status:"new"}`,
  `llm`→`{source:"llm", status:"new"}`, `search-snippet`→`{source:"search-snippet", status:"new"}`,
  `verified`/`bad` → `status` with `source:"manual"`. A `phones[]` entry can have both a discovery source and a
  human verdict, which the old single column could not express.

## 5.3 Call logging (dormant, but defined)

If the call campaign ever restarts, an outcome is **an event**, not a column:

```
outreach: {campaign_slug:"venue-2026", channel:"phone_call", status:"sent",
           org_id, at, actor:"mike", meta:{outcome:"voicemail|spoke|declined|callback", duration_s, note}}
pipeline.stage updated to contacted|visit_scheduled|declined by the same command.
```

CLI: `python -m sgc.cli org call <domain|org_id> --outcome voicemail --note "left message"`.

# 6. Testing

| Test | Assertion |
|---|---|
| `test_merge_preserves_human.py` | Seed a venue with `pipeline.stage="contacted"`, `phones[0].status="verified"`, a note; run `push` from a CSV that says `new`/`regex`; all three survive |
| `test_push_idempotent.py` | Two `push` runs → identical docs (envelope excluded) |
| `test_no_delete.py` | A venue absent from the CSV is untouched and reported, not removed |
| `test_exports.py` | `export` produces 80 source rows and the 69-phone/19-email totals from the imported data |

# 7. Acceptance Criteria

1. `python -m sgc.cli query organizations --where kind=venue --limit 100` → 80 docs; total `phones` = 69,
   `emails` = 19 (17 distinct normalized).
2. `python Venues/venue_contacts.py push --dry-run` prints planned upserts and writes nothing; `--apply` twice
   leaves 80 docs.
3. Simulated hand edit (`pipeline.stage="contacted"`, `phones[0].status="verified"`, one note) survives
   `export → scrape (skipped) → normalize → push --apply`.
4. `python Venues/venue_contacts.py call-list` regenerates `Venues/call_list.md` with the same 69 phone-bearing
   venues, ordered by priority then name.
5. `grep -rn "gspread\|worksheet\|write_rows\|ws.clear" Venues/` → 0 hits.
6. `Venues/README.md` describes Mongo + the ownership table, and no longer claims `push` preserves only five
   columns.

# 8. Risks

| Risk | Mitigation |
|---|---|
| Someone runs the old `pull` expecting a sheet | Alias prints a deprecation message pointing at `export`/`sgc.cli` |
| Scraper-owned merge overwrites a hand-added phone | Hand-added phones have `source:"manual"`; merge only inserts missing `e164` values |
| `phone_status` migration loses the `verified` verdict | Import (PRD 25) maps it before this PRD runs; acceptance #3 asserts preservation |
| Local CSVs diverge from Mongo | CSVs are outputs; `export` is the only writer of `data/sources.csv`/`venues.csv` |

# 9. Implementation Notes

- Keep the module's CLI shape (`pull|resolve-urls|scrape|normalize|push|call-list|all`) so habits don't break;
  only the sheet-facing steps change.
- `read_tab` mapped rows by header name already — reuse that mapping to build the upsert payload, then delete it.
- The script currently falls back to local CSVs when a read fails; with Mongo, a failure must be fatal (exit 1)
  and never silently use stale data.
- `Venues/README.md` is the operator doc; update the "Sheet-first" paragraph (line 9) and the `phone_status`
  claim (line 108).
