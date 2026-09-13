**SEATTLE GIVECAMP**

**Consulting Company Outreach**

_Product Requirements Document_

Version 0.1 — Draft

Author: Mike (Volunteer & Fundraising Lead)

| **Status** | **Version** | **Last Updated** | **Classification** |
| ---------- | ----------- | ---------------- | ------------------ |
| In progress | 0.1         | 2026-09-10       | Internal           |

> Parent PRD: `docs/prds/0-volunteer-channel-campaign.md`. This document scopes a new channel: recruiting **volunteers from Seattle-region consulting companies** (IT/tech/management consulting firms), delivered through the existing **GMailer** infrastructure.

# 1. Executive Summary

We are at **40 volunteers** and the campaign target is **251**. Consulting firms are one of the densest pools of high-value volunteers in Seattle: senior engineers, PMs, designers, and data folks — plus firms that encourage pro-bono/community hours and can send whole teams.

This PRD specifies a two-stage pipeline:

1. **Discovery** — build the most complete list we can of Seattle-region consulting companies from six source families: Clutch.co, Dun & Bradstreet (NAICS 5416), Management Consulted, WTIA, GeekWire "who's who" lists, and LinkedIn. Target: **300+ firms with websites** in a deduplicated registry.
2. **Delivery** — resolve contact emails for those firms and send them the volunteer ask through **GMailer** (reusing its Google Sheets → personalized HTML email → tracking machinery, with a new `consulting` profile), each message carrying a tracked signup link.

Nothing is sent until the operator has reviewed the first batch. All sending respects GMailer's existing 10-minute-per-email floor.

# 2. Background & Problem Statement

## 2.1 Current Situation

- Every other channel in the campaign (Meetup, Reddit, universities, nonprofits, hackathon platforms) reaches *individuals*. Nobody is targeting the region's **consulting firms as an audience** — and one consulting employee who signs up often pulls in teammates, because firms like the PR and team-bonding angle.
- `Consulting/` already exists in the repo with a stub: `clutch.py` (empty) and `web-parser/` (extracts "Visit Website" URLs from a Clutch page). That work stalled at "scrape one Clutch page" — this PRD turns it into a full discovery + outreach pipeline.
- GMailer (`GMailer/send_org_emails.py`) already sends campaigns to thousands of nonprofits: Sheets-driven, profile-based (`.env.<profile>`), rate-limited (600 s floor), with bounce cleanup and state files. It needs a **new data source** (consulting firms) and a **new copy template** — not new plumbing.

## 2.2 Constraints

- **Discovery is the hard part.** Clutch has hundreds of listed firms (plus niche category pages with different names); D&B lists ~4,819 NAICS 5416 profiles for Seattle alone (many are tiny or non-tech). The list must be **merged and deduplicated** or the GMailer will double-send.
- **Directories rarely expose emails.** Clutch/D&B give firm name + website. Email resolution is a separate step (contact pages, standard inbox patterns, LinkedIn).
- **Cold-email etiquette.** GMailer's 10-min send floor stays. No purchased email lists; no D&B subscription scraping that requires auth. Scrapers must be polite (robots.txt, ≥1 s delay).
- **Single operator + short timeline.** Discovery and resolution must be automatable to a "review and approve" workflow, not 500 manual lookups.

# 3. Goals & Success Metrics

## 3.1 Goals

- Build one deduplicated registry of Seattle-region consulting firms (target ≥300, stretch: 500+).
- Resolve a working contact email for ≥150 firms.
- Send the volunteer ask to every resolved firm via GMailer with a tracked link.
- Convert consulting staff into volunteers toward the 251 target — individually and as teams.

## 3.2 Success Metrics

| Metric | Target | Notes |
| ------ | ------ | ----- |
| Firms in registry (deduped by domain) | ≥300 | Merged from all six source families |
| Emails resolved | ≥150 | ≥50% resolution rate from registry |
| Emails sent | 100% of resolved | GMailer `consulting` profile |
| Reply rate | ≥5% | Cold B2B email benchmark |
| Signups attributed | ≥5 (stretch: 1 team) | `utm_source=consulting` + `utm_content` per firm |

# 4. Approach

## 4.1 Pipeline Overview

```
Discovery                     Registry                    Delivery
─────────                     ────────                    ────────
Clutch (scraper) ──┐
D&B 5416          ──┤          ┌─────────────────┐        GMailer
Management        ──┼────────► │ Google Sheet    │ ────►  (consulting profile)
Consulted         ──┤          │ "Consulting     │         personalized email
WTIA              ──┤          │  Companies"     │         + tracked link
GeekWire lists    ──┤          │ deduped by      │              │
LinkedIn search   ──┘          │ domain          │              ▼
                               └────────┬────────┘      signup (utm)
                                        │
                               email resolution
                               (contact page /
                                patterns / LinkedIn)
```

## 4.2 Discovery sources (ranked)

| # | Source | Method | Expected volume | Notes |
|---|--------|--------|-----------------|-------|
| 1 | **Clutch.co** — IT services + cloud consulting Seattle | Scraper (extend `Consulting/clutch.py` + `web-parser/`) | ~150–300 firms | Best quality: reviews, hourly rate, size. Fetch category pages: `/it-services/seattle`, `/it-services/cloud/seattle`, plus cybersecurity, managed IT (MSP), web dev. Paginate until empty. |
| 2 | **Dun & Bradstreet** — NAICS 5416 Seattle | Scraper, fallback manual export | up to ~4,819 profiles | "Everything, unfiltered." Expect anti-bot friction; scrape paginated listing pages only (no auth). Filter later by size/revenue/sub-NAICS to keep tech-relevant firms. |
| 3 | **Management Consulted** — top Seattle firms | Manual/simple parse | ~20–40 | Big 4 + regional shops; high-signal, low effort. |
| 4 | **WTIA** member directory | Scraper or manual | ~100+ | Tech trade association; filterable by category. |
| 5 | **GeekWire** "who's who" lists | Manual | ~10–30 | Occasional lists of Seattle consultancies; one-off harvest. |
| 6 | **LinkedIn** company search (location + industry) | Manual scroll or reuse `linkedin/` tooling | ~50–100 | Last resort, no scraping beyond existing tools. **Multi-day, one short session/day** (LinkedIn blocks heavy daily activity). |

Every row records its `source`; overlapping firms merge on normalized domain.

## 4.3 The two asks (one email, both on the table)

1. **Volunteer ask** — invite their staff to sign up as individual volunteers (developers, PMs, designers, QA, data). GiveCamp is a great résumé/portfolio builder and team-builder.
2. **Team ask** — invite the firm to field a small team and get named recognition (ties into PRD #9, sponsor/corporate outreach). A firm team counts 3–6 volunteers at once.

The LLM drafts one email per firm combining both asks; the operator approves the first batch before anything sends.

# 5. Component Specifications

## 5.1 Clutch scraper (`Consulting/`)

- Extend the existing `web-parser/src/parser.py` (requests + BeautifulSoup) into a real scraper:
  - Input: list of category URLs (start: IT services, cloud, cybersecurity, MSP, web dev — all `/.../seattle`).
  - Extract per firm: `name`, `website_url` (the "Visit Website" button), `clutch_url`, `reviews`, `hourly_rate`, `company_size`, `services`.
  - Follow pagination (`?page=2…`) until no results or a cap (e.g. 20 pages/category).
  - Politeness: 1–2 s delay, `User-Agent`, respect `robots.txt`.
- Output: `Consulting/data/clutch_raw.csv`.

## 5.2 D&B scraper (`Consulting/dnb.py`)

- Target: `https://www.dnb.com/business-directory/company-information.management_scientific_and_technical_consulting_services.us.washington.seattle.html` (+ sub-NAICS pages if present).
- Extract per firm: `name`, `dnb_url`, `revenue`, `employees`, `location`.
- **Anti-bot risk:** if pagination is blocked or CAPTCHA'd after N pages, stop, log what we got, and fall back to manual export of the visible list. Never attempt auth bypass.
- Output: `Consulting/data/dnb_raw.csv`.

## 5.3 Curated lists (Management Consulted, WTIA, GeekWire)

- Low-volume: manual copy or a one-off parse into `Consulting/data/curated_raw.csv` with `source` set to the list name.
- WTIA directory: attempt a simple scraper first; fall back to manual.

## 5.4 LinkedIn (optional, last, multi-day)

- Company search with location=Seattle + industry=IT Services/Consulting; harvest company names + websites manually (or reuse `linkedin/` tooling only as already permitted).
- **Hard constraint from Mike:** LinkedIn blocks accounts that do too much in one day. Spread the pull over **many days** — one short session per day (≤~20–30 profile/company views), never back-to-back bursts. Resumable state so each day's session continues where the last left off.

## 5.5 Normalizer + registry (`Consulting/normalize.py`)

- Merge all `*_raw.csv` → one registry. Dedupe key: **normalized domain** (strip `www.`, lowercase, drop subdomain noise).
- Filter: keep firms with a Seattle/WA-region signal (city matches Seattle metro; if unknown, keep and mark `region_confidence`).
- Write to a Google Sheet: new tab **`Consulting Companies`** in the existing GMailer sheet (same service account, `GMailer/seattlegivecamp-1373-0bf9a18afc34.json` has write access).

**Sheet columns:** `company, website, email, contact_name, clutch_url, dnb_url, source(s), services, company_size, city, email_status, send_status, tracked_link, notes`

## 5.6 Contact resolution (`Consulting/resolve_emails.py`)

Per firm with `email` empty, in order:
1. Fetch the website's `/contact` and `/about` pages; extract `mailto:` links (reuse `web-parser` utils).
2. Fall back to standard patterns on the domain: `info@`, `hello@`, `contact@` — **validate** via SMTP `RCPT TO` probe or MX check before marking resolved (never guess-send).
3. Optional: LinkedIn company page → key contacts (manual or existing `linkedin/` tooling).
4. Stop conditions: give up after 3 attempts per firm; mark `email_status=unresolved` and leave for manual review. Unresolved firms are **not sent**.

## 5.7 GMailer integration

- New profile: create `GMailer/.env.consulting` (copy of `.env` structure; `SENDER_EMAIL`, `SENDER_PASSWORD`, `GOOGLE_SHEET_URL`, `PROFILE_NAME=consulting`).
- Reuse `send_org_emails.py`:
  - New tab `Consulting Companies` is the source (mirror the nonprofit columns it expects; `Email` column must line up — see repo memory `gmailer-sheets.md`).
  - New HTML template (consulting ask with both volunteer + team angles), generated the same way as existing templates.
  - Tracked links per firm: `https://givebutter.com/WlAKAi?utm_source=consulting&utm_medium=email&utm_campaign=volunteer2026&utm_content=<firm-slug>`.
- Keep the 600 s send floor. Bounce handling and send-state reuse existing GMailer machinery (`clean_bounces.py`, state files).
- **Human gate:** first batch (10 emails) drafted → operator review → approve → send; then subsequent batches via the same review loop.

# 6. Non-Functional Requirements

| Category | Requirement |
| -------- | ----------- |
| Politeness | All scrapers: ≥1 s delay, real UA, robots.txt respected, no auth bypass, stop-on-CAPTCHA |
| Data hygiene | No purchased lists; only publicly listed firms; dedupe by domain before any send |
| Compliance | All outgoing mail obeys GMailer's existing 600 s floor; one email per firm (no repeats) |
| Idempotency | Registry statuses (`email_status`, `send_status`) make re-runs safe — a firm is never double-sent |
| Recoverability | Raw CSVs kept per source; registry can be rebuilt from raw data at any time |

# 7. Implementation Phases

| Phase | Deliverable | Exit criteria |
| ----- | ----------- | ------------- |
| 1. Clutch scraper | `clutch_raw.csv` | ≥150 firms, ≥90% with website |
| 2. D&B + curated | `dnb_raw.csv`, `curated_raw.csv` | ≥100 additional firms or documented anti-bot stop |
| 3. Normalize + dedupe | `Consulting Companies` tab | ≥300 rows, 0 duplicate domains |
| 4. Email resolution | `email` populated | ≥150 resolved, rest marked unresolved |
| 5. GMailer campaign | `.env.consulting` + template + tracked links | 10-email review batch approved by Mike |
| 6. Send + track | sends logged, bounces cleaned | 100% of resolved sent; attribution live in GiveButter |

# 8. Open Questions

- Should D&B's ~4,800 profiles be narrowed to NAICS 5415 (computer systems design) to stay tech-focused, or keep all of 5416 and let the normalizer filter?
- Is a `hello@` pattern guess acceptable, or resolution must be contact-page/LinkedIn only? (Current spec: MX-checked patterns allowed.)
- Does Mike want the team ask in email #1, or a follow-up sequence after individual signups?
- Do we have spare Gmail sending capacity for ~150+ additional emails given GMailer's existing nonprofit volume?

# 9. Risks

| Risk | Mitigation |
| ---- | ---------- |
| Clutch/D&B block scraping | Politeness + stop-on-CAPTCHA; curated lists + LinkedIn as backup sources |
| LinkedIn account restriction | Hard rule: ≤1 short session/day, spread over many days; never bulk-load in one sitting |
| Low email resolution rate | MX-checked pattern fallback; unresolved firms go to manual review, not dropped silently |
| Cold email goes to spam | GMailer's existing warm-up/rate discipline; personalized copy; no attachments on first touch |
| Firm inboxes ignore generic HR-like asks | Ask is addressed to team leads ("bring your team / pro-bono hours"), not generic recruiting |
| Double-send across sources | Domain-based dedupe is the single source of truth before send |

---

> **Completion rule:** when this PRD is complete (implemented and verified), move this file into `docs/prds/completed/`.

_- End of Document -_
