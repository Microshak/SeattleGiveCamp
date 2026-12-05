# `Venues/` — venue contact discovery

Tools for [PRD #22](../docs/prds/22-venue-contact-discovery.md): turn the venue
shortlist in [`brainstorm-venues.md`](../brainstorm-venues.md) into a **call/email
list** for finding a replacement host venue (we lost Microsoft Building 122).
Data lives in MongoDB (`organizations[kind=venue]`); the CSVs are exports.

## What it does

**Mongo-first.** One document per venue; the local CSVs are exports.

| Store | Role |
| --- | ---- |
| `organizations[kind=venue]` | **Source of truth** — `attributes.discovery`, `phones[]`, `emails[]`, `pipeline`, `notes[]` |
| `data/sources.csv` | Export of the discovery state (`export`) |
| `data/venues.csv` | Export of the sheet-shaped call/email registry (`export`) |
| `call_list.csv` / `call_list.md` | Prioritized call list generated from Mongo |

Field ownership is enforced in code:

| Owner | Fields |
| --- | --- |
| Scraper (`venue_contacts.py`) | `attributes.discovery`, `phones` (adds missing numbers only), `emails` (adds missing addresses only), `attributes.venue.url_*` |
| Human (`sgc.cli`) | `pipeline.*`, `notes`, `phones[].status`, `emails[].status`, `tags` |

The 1-2-3 flow:

1. **Get contacts** — `export` reads MongoDB (bootstrapping from `data/venues_seed.csv` is no longer needed), `scrape` fetches each site and fills in phone/email.
2. **Call or email** — phone rows are Mike's call list; email-only rows go through GMailer.
3. **Record** — `pipeline.stage` / `notes` / phone/email statuses live in Mongo. `push` **never overwrites or deletes** them.

Pipeline steps:

| Step | What it does |
| ---- | ------------ |
| `export` (`pull` alias) | Export MongoDB → `data/sources.csv` + `data/venues.csv` |
| `resolve-urls` | Find each venue's official website via SearXNG; write `attributes.discovery` back to Mongo |
| `scrape` | Fetch rental/facilities/contact pages; extract phone + email (+ optional local-LLM fallback) |
| `normalize` | Normalize phones (`+1XXXXXXXXXX`), dedupe by domain, map to the output schema → `data/venues.csv` |
| `call-list` | Build `data/call_list.csv` + `call_list.md` from Mongo |
| `push` | Upsert each CSV row's scraper-owned fields into Mongo; `--dry-run` is the default, `--apply` writes |

## Quick start

```bash
cd /home/microshak/Source/SeattleGiveCamp

# 0) start the local search backend (needed by resolve-urls)
cd Venues/searxng && docker compose up -d && cd ../..

# 1) contacts
.venv/bin/python Venues/venue_contacts.py export               # Mongo -> CSV
.venv/bin/python Venues/venue_contacts.py resolve-urls         # find official sites
.venv/bin/python Venues/venue_contacts.py scrape --limit 6     # smoke test
.venv/bin/python Venues/venue_contacts.py scrape --llm         # full run with LLM fallback
.venv/bin/python Venues/venue_contacts.py push --apply        # upsert into MongoDB

# or the whole thing
.venv/bin/python Venues/venue_contacts.py all --llm

# local CSV only (deprecated)
.venv/bin/python Venues/venue_contacts.py all --local
```

Flags:

- `--limit N` — only the first N sites (smoke test).
- `--only "bothell"` — filter by venue name.
- `--llm` — when regex finds nothing on a page, ask the local LLM
  (`llm-server`) to pull contacts from the page text. Never invents values.
- `--rescan` — re-scrape rows that already have a status (default: only `new`/`error`).
- `--local` — deprecated; CSVs are always exports now.
- `--delay 1.0` — seconds between requests (default 1s; honors `Crawl-delay`).
- `--max-pages 8` — how many candidate paths to probe before the homepage.
- `--ignore-robots` — bypass robots.txt. **Only for sites you're allowed to check.**

## Search backend (SearXNG, local)

The `resolve-urls` step searches the web to find venues' official sites. It uses a
**local SearXNG instance** (free, no API keys or paid tiers), falling back to
Bing → Brave → Mojeek if SearXNG isn't running.

```bash
cd Venues/searxng
docker compose up -d          # start (image: searxng/searxng:latest)
docker compose ps             # status
docker compose logs -f core   # logs
docker compose down           # stop
```

- Listens on **http://localhost:8888** (port 8080 is already used by the local LLM server).
- Config: `core-config/settings.yml`. `search.formats` **must include `json`** —
  that's the format the resolver queries.
- The secret is generated into `searxng/.env` (gitignored).
- Point the resolver elsewhere with `SEARXNG_URL=http://host:port` if needed.
- To update: `docker compose pull && docker compose up -d` (always tracks `latest`).

## Behavior notes

- **Politeness:** ≥1s delay, `robots.txt` respected, no auth-walled pages, no
  bulk crawling. A `403`/`404` `robots.txt` is treated as "no rules published"
  (many WAFs return 403 for robots.txt).
- **Page priority:** `/venue-rental`, `/rentals`, `/event-space`, `/facilities`
  are probed *before* `/contact` and the homepage — so we get the **events/
  facilities number**, not a generic main line.
- **Blocked sites are flagged, not silently skipped.** If `robots.txt` disallows
  crawling (e.g. **DigiPen**), or the site blocks automated fetch (e.g.
  **Bellevue College**), the `notes` column gets
  `[robots.txt disallows crawling — look up manually]` or
  `[site blocked the automated fetch — verify manually]`. Mike looks those up
  by hand — there are only a handful, and the top leads are worth the manual check.
- **UA:** defaults to a normal browser User-Agent because many venue sites 403
  anything else. Override with `VENUE_USER_AGENT=...` if you prefer.
- **No fabrication:** every phone/email carries a `source_url`. `phones[].status`
  is `regex` or `llm`; Mike flips it to `verified`/`bad` as he calls.

## Calling & emailing (the 1-2-3 outcome loop)

- **Call from:** the `Venues` tab (phone rows) or the generated `call_list.md` / `data/call_list.csv`
  (sorted by priority, with a per-category angle). Script: **`call_script.md`**.
- **Log every call** in the `Venues` tab: `call_status`, `call_outcome`, `call_date`.
  `push` preserves these fields, so re-running the pipeline never wipes them.
- **Email the email-only rows** with GMailer (profile already created):

  ```bash
  cd GMailer && python send_org_emails.py venue --limit 10   # review batch first
  ```

  The `Venues` tab is GMailer-shaped (`Name` + `Email`), and blank emails are skipped automatically.
  **Review the 10-email batch before widening it.**

## Dependencies

Installed in the project venv: `requests`, `beautifulsoup4`, `gspread`,
`python-dotenv`. `openai` (for `--llm`) is already used by
`volunteer_campaign/copy_generator.py`.

## Manual follow-ups

- Fill in `website` for the ~32 rows that still need a URL (`resolve` prints them).
- The real-browser fallback (real Chrome via CDP, as in `Consulting/browser.py`)
  is the documented next step for WAF-blocked sites — not built yet.
