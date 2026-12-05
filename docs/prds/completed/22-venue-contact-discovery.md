**SEATTLE GIVECAMP**

**Venue Contact Discovery & Call/Email Sheet**

_Product Requirements Document_

Version 0.1 — Draft

Author: Mike (Volunteer & Fundraising Lead)

| **Status** | **Version** | **Last Updated** | **Classification** |
| ---------- | ----------- | ---------------- | ------------------ |
| Draft      | 0.1         | 2026-09-12       | Internal           |

> **Parent:** `brainstorm-venues.md` (the venue option brainstorm). **Sibling:** venue-outreach campaign PRD (next — calling script + GMailer emails). This PRD covers **only the data problem**: getting a phone number and/or email for every venue candidate, in one sheet Mike can work from.

> **✅ CLOSED 2026-09-25** — a team member secured a replacement venue, ending the venue search. The contact-sheet tooling was delivered and is kept for reference; the outreach campaign (PRD #23) was never needed.

# 1. Executive Summary

Microsoft Building 122 is no longer available. Replacing it means **calling a lot of places** — and we don't have the numbers. Today the venue shortlist lives in a brainstorm doc with names and *no contact details*.

This PRD specifies a small, local pipeline that turns a list of venue URLs into a **working call/email sheet**, driven by two Google Sheet tabs:

- **`Venue Sources` (input)** — the places whose contacts we still need, each with a **`status`** (`new` → `found` / `no_contacts` / `blocked` / `error` / `skipped`) so it's obvious at a glance what still needs work.
- **`Venues` (output)** — the call/email sheet: one row per venue with phone, email, contact name, and the call/send record columns.

Steps:

1. **Pull** the input list from the sheet (bootstrapping it from the seed CSV on first run).
2. **Scrape** each venue's contact / about / **facility / rental** pages for **phone numbers, emails, contact names, and department names**.
3. **Extract with the local LLM** (`llm-server`, Qwen) when a page is messy — the fallback for a number buried in a footer or a JS widget.
4. **Normalize + validate** (US phone format, MX-check emails, dedupe by domain).
5. **Push** the output tab (+ `Venue Tracking`) and write each input row's status back.

**Split for delivery (the 1-2-3 loop):** get contacts → **call the phone rows / GMailer the email-only rows** → **record the outcome** in the `Venues` tab (`call_status`, `call_outcome`, `send_status`), which the next `push` preserves. `Venues` has `Name` and `Email` columns, so it's directly readable by GMailer (which already skips blank emails at runtime).

# 2. Background & Problem Statement

## 2.1 Current Situation

- Host venue lost; a **call campaign** is the fastest path to a replacement (facilities decisions happen on the phone, not in a cold inbox).
- `brainstorm-venues.md` lists ~60 candidate venues across 9 categories (nonprofits, colleges, corporate, coworking, libraries, halls, hotels…) — **with zero contact details**.
- We already own the two pieces this needs: the local **`llm-server`** (Qwen via llama.cpp) and the **GMailer** sheet + send machinery.
- Scraping patterns are already proven in `Consulting/` (real-Chrome fallback, politeness, dedupe by domain, MX-check emails, `gspread` write quirks).

## 2.2 Constraints

- **Timeline.** Every day without a venue is a day of event-planning lost. Discovery must run in **hours**, not days.
- **Phone numbers are often not in the HTML.** They live in footers, images, PDFs, or JS-rendered "Contact" widgets. The pipeline must have an LLM/fallback path and must **never fabricate** a number.
- **One sheet, two uses.** Mike calls from it; GMailer emails from it. The schema must satisfy both (GMailer requires a `Name` column and an `Email` column).
- **Politeness.** Public pages only, ≥1 s delay, real User-Agent, `robots.txt` respected, no auth-walled content.
- **Accuracy.** A wrong phone number wastes a call. Mark `phone_status` per number and keep the `source_url` so Mike can confirm.
- **No purchased data.** Public listings only.

# 3. Goals & Success Metrics

## 3.1 Goals

- A **single sheet** with one row per venue, every row carrying either a **verified-format phone** or an **email** (ideally both).
- **Call list** (has phone) and **email list** (email only) both available from that one sheet.
- Prioritized so Mike calls the **highest-probability venues first**.
- Re-runnable: add a venue → re-run → new contact details appear, no duplicate rows.

## 3.2 Success Metrics

| Metric | Target | Notes |
| ------ | ------ | ----- |
| Venues in registry | ≥60 | Seeded from `brainstorm-venues.md` |
| Rows with a **phone number** | ≥45 (75%) | Primary success metric — these become calls |
| Rows with an **email** | ≥40 | Fallback delivery via GMailer |
| Rows with a **named contact or department** | ≥30 | Improves both call and email outcomes |
| Phone numbers that connect | ≥80% | Tracked in `call_status`; repairs bad data |
| Wall-clock to first sheet | < 1 hour after seed list is confirmed | Regex-first, LLM only where needed |
| Cost | $0 | Local LLM, no paid APIs |

# 4. Approach

## 4.1 Pipeline Overview

```
Seed list                    Enrich                        Deliver
─────────                    ──────                        ───────
brainstorm-venues.md   ──►   resolve official site   ──►   Venues (Sheet tab)
  (+ manual rows)              │                            ├─ phone  ─► Mike CALLS
                               ▼                            └─ email  ─► GMailer
                        fetch contact / about /
                        facilities / rentals pages
                               │
                               ▼
                    extract phone + email + name
                    (regex first, local LLM fallback)
                               │
                               ▼
                    normalize + validate + dedupe
                    (E.164, MX check, domain)
```

## 4.2 Step 1 — Seed list

- Start from `brainstorm-venues.md` §10 shortlist + each category's named venues.
- Write to `Venues/data/venues_seed.csv` (already created — see §5.1).
- Each seed row: `name, category, city, website (if known), search_hint, priority, notes`.

## 4.3 Step 2 — Resolve the official site

For rows without a `website`:
1. Use a small **known-URL table** for the obvious ones (schools, libraries, big orgs).
2. Else **search** (manual or a light search call) and record the official domain.
3. **Never** trust an aggregator/Yelp/ZoomInfo URL as the source of truth — use it only to *find* the official site.

## 4.4 Step 3 — Find the right pages to scrape

Fetch, in order (stop when a phone is found):
1. `/contact`, `/contact-us`
2. `/about`, `/about-us`
3. **`/facilities`, `/venue-rental`, `/rentals`, `/events`, `/event-space`, `/room-rental`** ← *the money pages for our use case*
4. Homepage footer (phones often only appear there)

## 4.5 Step 4 — Extract (regex first, LLM fallback)

- **Regex pass:** emails (`mailto:` + text), US phone patterns (`(206) 555-1212`, `206-555-1212`, `206.555.1212`, `+1 206 555 1212`), plus `tel:` links.
- **Local LLM pass** (only if regex found nothing, or found only a generic `info@`): send the page's visible text to `llm-server` with a strict extraction prompt and get back JSON:
  ```json
  {"phones":[{"number":"206-555-1212","label":"Event rentals","department":"Facilities"}],
   "emails":[{"email":"events@example.org","label":"Venue rentals"}],
   "contacts":[{"name":"Jane Doe","title":"Facilities Manager","department":"Event Services"}]}
  ```
  Rules: extract **only** what appears verbatim in the page text; never construct a plausible number; return `null` if unsure.
- **Rendering fallback:** if a page is JS-only, re-fetch with the real-Chrome CDP launcher (`Consulting/browser.py` pattern), not headless automation.
- Record `source_url` for every extracted value.

## 4.6 Step 5 — Normalize, validate, dedupe

| Field | Rule |
| ----- | ---- |
| `phone` | Normalize to `+1XXXXXXXXXX`; reject <10 digits; keep the original formatting in `phone_raw` |
| `phone_status` | `regex` / `llm` / `verified` (Mike confirmed by calling/answering) / `bad` (disconnected) |
| `email` | MX-check the domain; reject known-bad patterns; validate with the GMailer `EMAIL_RE` |
| `email_status` | `mx-candidate` / `verified` / `unresolved` |
| Dedupe | By normalized domain, then by phone; a venue appears once |
| Dedupe vs. existing | Don't re-add a venue already in the sheet (`Name` match) |

## 4.7 Step 6 — Write the sheets

Three tabs in the **existing GMailer spreadsheet** (same service account that already has write access):

1. **`Venue Sources`** — the **input** tab. One row per candidate, with the acquisition `status`. This is the "what do we still need contacts for" list.
2. **`Venues`** — the **output** tab. One row per venue; **contains `Name` and `Email`** so GMailer can read it directly. Mike works from this tab.
3. **`Venue Tracking`** — GMailer's send log (`Name | Who | Email`), matching the existing `Consulting Tracking` shape.

**`Venue Sources` columns:** `Name, website, category, city, priority, notes, status, found, phone, email, last_run, source_url`

- `status` — `new` (needs contacts) → `found` / `no_contacts` / `blocked` (robots or WAF) / `error` / `skipped` (no URL)
- `found` — quick summary, e.g. `phone+email`
- `last_run` — timestamp of the last scrape attempt

A `priority` column and a `call_status` column drive Mike's call loop; a `send_status` column prevents double-emailing.

**To add a venue later:** add a row to `Venue Sources` with a `website` and `status=new`, then run `pull` → `scrape` → `push`.

# 5. Component Specification

## 5.1 `Venues/data/venues_seed.csv` (created)

Seed rows from the brainstorm, with the columns above. Phones/emails intentionally blank — the scripts fill them.

## 5.2 `Venues/venue_contacts.py` ✅ implemented

One script, five steps (`pull` / `scrape` / `normalize` / `push`, or `all`). ✅
**Sheet-first:** the input list lives in the `Venue Sources` tab. See `Venues/README.md`.

- **`pull`** — reads the `Venue Sources` tab, creating and bootstrapping it from `data/venues_seed.csv` on first run; caches locally to `data/sources.csv`. Rows without a `website` are flagged for manual lookup (32 of 79 at time of writing). Aggregators (Yelp/ZoomInfo) are never used as the source of truth.
- **`scrape`** — per site, probes `/venue-rental`, `/rentals`, `/event-space`, `/facilities` **before** `/contact` and the homepage (so we get the *events/facilities* number, not a generic main line), stopping at the first page that yields a contact. Regex extraction → optional `--llm` fallback via `llm-server` (`ensure_llm_server()`).
- **`normalize`** — normalizes phones to `+1XXXXXXXXXX`, MX-candidate emails, dedupes by domain, maps to the sheet schema → `Venues/data/venues.csv`.
- **`push`** — writes the `Venues` output tab + `Venue Tracking`, and updates the input tab's statuses; uses the proven `gspread` shape `ws.update(values, "A1", raw=True)` (values first). **Preserves `call_status` / `call_outcome` / `send_status` already recorded by Mike** — a re-run never clobbers manual work.

### Verified behavior (smoke test, 6 sites)
| Site | Result |
| ---- | ------ |
| El Centro de la Raza | ✅ phone `(206) 957-4634` |
| UW Bothell | ✅ facilities phone + `uwbfs@uw.edu` |
| Cascadia College | ✅ venue-rental phone + `info@cascadia.edu` |
| LWTech | ✅ venue-rental phone |
| **DigiPen** | ⛔ `robots.txt` disallows all crawling → flagged **"look up manually"** |
| **Bellevue College** | ⛔ site blocks automated fetch (403) → flagged **"verify manually"** |

**Design decisions from testing:**
1. **Blocked sites are flagged, not silently skipped** — a `notes` marker is written so a missing phone is never mistaken for "no phone exists."
2. **A `403`/`404` `robots.txt` is treated as "no rules published"** (many WAFs 403 `robots.txt`); a real `Disallow: /` **is** honored (DigiPen).
3. **UA defaults to a normal browser string** — venue sites 403 anything else. Overridable via `VENUE_USER_AGENT`.
4. **Crawl-delay is honored** (e.g. DigiPen's `Crawl-delay: 5`) in addition to `--delay`.
5. **No fabrication** — every value carries `source_url`; `phone_status` is `regex`/`llm`, and Mike promotes it to `verified`/`bad` by calling.

### Still to build
- **Real-Chrome CDP fallback** (as in `Consulting/browser.py`) for WAF-blocked sites like Bellevue College. Until then those are manual lookups — acceptable because only the top-10 leads really matter.


## 5.6 Sheet schema — `Venues` tab

| Col | Field | Purpose |
| --- | ----- | ------- |
| A | `Name` | **GMailer-required.** Venue name |
| B | `category` | nonprofit / college / corporate / coworking / library / hall / hotel |
| C | `address` | Street address |
| D | `city` | For routing/travel |
| E | `website` | Source of truth |
| F | **`phone`** | `+1XXXXXXXXXX` — the call column |
| G | `phone_raw` | As printed on the site, e.g. `(206) 957-4634` (for dialing/eyeballing) |
| H | `phone_alt` | Second number (e.g. a direct line) — useful if the main one dead-ends |
| I | `phone_label` | e.g. "Venue rentals", "Facilities", "Main" |
| J | `department` | e.g. "Facilities", "Event Services" |
| K | `contact_name` | Who to ask for |
| L | `contact_title` | |
| M | **`email`** | **GMailer-required.** Blank if none → GMailer skips |
| N | `email_alt` | Second email |
| O | `email_status` | mx-candidate / verified / unresolved |
| P | `phone_status` | regex / llm / verified / bad |
| Q | `priority` | 1 = call first … 3 = email only |
| R | `best_time` | Best window to call |
| S | `call_status` | new → queued → called → voicemail → no_answer → callback → interested → scheduled → declined → dead |
| T | `call_outcome` | Free text (who you spoke to, what they said) |
| U | `call_date` | |
| V | `send_status` | For the email half (blank → sent) |
| W | `tracked_link` | GMailer UTM link |
| X | `source_url` | Where the contact detail came from |
| Y | `notes` | Manual-lookup flags land here (robots-blocked / fetch-blocked) |

## 5.7 GMailer integration (email-only venues)

- New profile `GMailer/.env.venue`: `GOOGLE_SHEET_NAME=Venues`, `OUTREACH_TRACKING_TAB=Venue Tracking`, `EMAIL_HTML_FILE=venue.html`, `FILTER=FALSE`, 600 s floor.
- New template `GMailer/email/venue.html` (venue ask, per-category variants come in the sibling PRD).
- GMailer already **skips blank/invalid emails at runtime** → the same `Venues` tab works for both calling and emailing.

# 6. Non-Functional Requirements

| Category | Requirement |
| -------- | ----------- |
| Accuracy | Never fabricate a phone/email; every value carries `source_url`; uncertain values stay blank |
| Politeness | ≥1 s delay, real UA, `robots.txt`, page cap, stop-on-block |
| Rate limits | Global cap on requests/minute; local-only LLM |
| Idempotency | Re-run adds no duplicates; existing sheet rows preserved |
| Auditability | Raw evidence in `venues_contacts.csv`; registry rebuildable |
| Privacy | Public business contacts only; no personal cell phone scraping |
| Cost | $0 — local LLM only |

# 7. Implementation Phases

| Phase | Deliverable | Exit criteria |
| ----- | ----------- | ------------- |
| 1. Seed | `venues_seed.csv` | 80 venues, prioritized ✅ |
| 2. Input sheet | `Venue Sources` tab | ✅ created + bootstrapped with 80 rows + `status` |
| 3. Scrape contacts | `venues_contacts.csv` | 🟡 smoke-tested (6 sites); full 48-site run pending — target ≥45 phones, ≥40 emails |
| 4. LLM extraction | `--llm` pass | Recovers contacts from the messy pages regex missed |
| 5. Output sheet | `Venues` + `Venue Tracking` tabs | ✅ created; 🟡 populates as the scrape runs |
| 6. Feedback loop | `phone_status=verified/bad`, `call_status` updated | Bad numbers fixed; connect rate tracked; `push` preserves these |
| 7. Email half | `GMailer/.env.venue` + `venue.html` | Email-only venues sent (PRD #23) |

# 8. Open Questions

- Does the venue campaign use the **same spreadsheet** as consulting/nonprofits, or its own? (Spec defaults to the same GMailer sheet, new tabs.)
- Is there a **budget** line for a paid venue? Affects `priority` (free/nonprofit venues first).
- Is **Oct 16–18 locked**? If not, the call script should ask about date alternatives.
- Do we have **COI / liability insurance** ready to send? Many venues ask on the first call.
- Should the LLM pass also read **PDFs** (facility packets) or HTML only for v1? (Spec: HTML only in v1; PDFs are a stretch.)
- Who is "we" for the **email half** — same `michael@` sender, or a venue-specific address?

# 9. Risks

| Risk | Mitigation |
| ---- | ---------- |
| Wrong/generic numbers (main switchboard only) | Prefer `phone_label`/`department`; ask for "event facilities" on the call; LLM mines facilities pages specifically |
| Phone numbers inside images/PDFs | Real-Chrome render fallback; manual entry for the top-10 leads |
| Site blocks scraping | Politeness + stop-on-block; manual fill for the shortlist (only ~10 calls matter most) |
| JS-only contact widgets | CDP real-browser fetch (`Consulting/browser.py` pattern) |
| LLM hallucinating a number | Prompt returns only verbatim text + `source_url`; `phone_status=llm` flagged for eyeballing |
| Email half gets sent to `info@` dull inboxes | That's why calls are primary; emails are the backup delivery |
| Duplicate sends/rows | Domain dedupe + `send_status` + `Name` match against existing rows |

---

> **Completion rule:** when this PRD is complete (implemented and verified), move this file into `docs/prds/completed/`.

_- End of Document -_
