**SEATTLE GIVECAMP**

**Staffing & Recruiting Agency Outreach**

_Product Requirements Document_

Version 0.1 — Draft

Author: Mike (Volunteer & Fundraising Lead)

| **Status** | **Version** | **Last Updated** | **Classification** |
| ---------- | ----------- | ---------------- | ------------------ |
| Draft      | 0.1         | 2026-09-11       | Internal           |

> Parent PRD: `docs/prds/0-volunteer-channel-campaign.md`. Sibling of `8-consulting-company-outreach.md` — same discovery + GMailer delivery pattern, different audience. Delivery reuses the existing **GMailer** infrastructure.

# 1. Executive Summary

Staffing and IT recruiting agencies sit on a **bench of exactly the people we need**: software engineers, data analysts, PMs, QA, and designers who are *between contracts right now* and looking for portfolio work, networking, and a line on their résumé. A recruiter who forwards our link can reach dozens of qualified, available professionals in one action — and the agency gets goodwill (and warm candidate relationships) for promoting community volunteering.

This PRD specifies a **discovery → registry → email resolution → GMailer send** pipeline for Seattle-metro staffing/recruiting agencies, reusing the machinery built for PRD #8 (Consulting). The audience is the **branch/office recruiter or community/DEI lead**, not a generic `info@` inbox.

# 2. Background & Problem Statement

## 2.1 Current Situation

- PRD #8 built a consulting-firm pipeline (119 firms, Clutch + Management Consulted, email resolution, GMailer `consulting` profile). That pipeline is **audience-agnostic plumbing** — a new audience is a new registry + a new copy variant, not new code.
- Staffing agencies have never been contacted. They are high-leverage because each agency = many candidates, and they actively *want* reasons to engage their bench (community events, skills showcases, referrals).
- The current `consulting.html` copy is written for a firm's own staff; recruiters need a **different angle** ("share this with candidates on your bench").

## 2.2 Constraints

- **Directories are messy.** Staffing agencies rank on Clutch, Glassdoor, LinkedIn, Indeed, and "best staffing agencies in Seattle" listicles. Much of it is scrapable; LinkedIn is not (hard rule: ≤1 short session/day).
- **Recruiter emails are rarely published.** Prefer named recruiters from public agency "meet the team" pages; fall back to MX-checked `info@`/`jobs@`.
- **Cold-email etiquette.** No purchased lists; publis sources only; GMailer ≥600 s floor; stop-on-block scraping; no auth bypass.
- **Don't spam a bench.** One email per agency asking the recruiter to share. We do **not** ask for their candidate database.

# 3. Goals & Success Metrics

## 3.1 Goals

- Build a deduplicated registry of **Seattle-metro staffing & IT recruiting agencies** (target ≥60).
- Resolve a named recruiter/manager or validated inbox for ≥40.
- Send a recruiter-framed ask via GMailer with a tracked link.
- Turn agency *bench* talent into volunteers (and agency recruiters themselves, who are often ex-tech).

## 3.2 Success Metrics

| Metric | Target | Notes |
| ------ | ------ | ----- |
| Agencies in registry (deduped by domain) | ≥60 | Seattle metro first, then PNW/remote |
| Emails resolved | ≥40 | Named recruiter preferred |
| Emails sent | 100% of resolved | GMailer `staffing` profile |
| Reply rate | ≥5% | Cold B2B benchmark |
| Signups attributed | ≥8 | `utm_source=staffing` |

# 4. Approach

## 4.1 Pipeline Overview

```
Discovery                    Registry                  Delivery
─────────                    ────────                  ────────
"Best staffing agencies       ┌───────────────┐        GMailer
 in Seattle" listicles  ──┐    │ Google Sheet  │        (`staffing` profile)
 Clutch staffing category ├──► │ "Staffing     │ ────►  recruiter-framed email
 Glassdoor / Indeed       │    │  Agencies"    │        + tracked link
 Agency "our team" pages  ┘    │ deduped by    │             │
                               │ domain        │             ▼
                               └──────┬────────┘       signup (utm)
                                      │
                             recruiter email resolution
                             (team page / patterns / LinkedIn)
```

## 4.2 Discovery sources (ranked)

| # | Source | Method | Expected | Notes |
|---|--------|--------|----------|-------|
| 1 | "Best staffing agencies in Seattle" listicles + local business journals | One-off parse | ~30–60 | Highest signal; short lists of real local firms |
| 2 | **Clutch.co** — staffing/recruiting category, Seattle | Reuse `Consulting/clutch.py` + `web-parser/` | ~20–40 | Same scraper, new category slugs |
| 3 | Agency **"our team" / "meet the recruiters"** pages | Scrape | 1–3 names each | Feeds email resolution directly |
| 4 | Glassdoor / Indeed company lists (staffing, Seattle) | Manual/parse | ~20–40 | Names + reviews; no emails |
| 5 | LinkedIn company + recruiter search | Manual, **multi-day** | ~20–40 | ≤1 short session/day (Mike's hard rule) |
| 6 | WA Staffing Association / ASA member lists | Manual | ~10–20 | Trade-association credibility |

## 4.3 Target segmentation

| Segment | Examples | Angle |
| ------- | -------- | ----- |
| Large IT staffing | TEKsystems, Robert Half Technology, Insight Global, Apex Systems, Randstad Digital, Kforce, Collabera, Judge Group | "Share with your bench; group of contractors can volunteer together" |
| Boutique/regional tech recruiting | ProFocus Technology, VanderHouwen, Prime Team Partners, Hunt Source, Betts Recruiting | Personal note to the branch lead; higher reply rate |
| Design/creative staffing | Creative Circle, Aquent, Robert Half Marketing & Creative | **Designers** — the gap channel |
| Data/analytics staffing | (specialty boutiques) | Data + BI volunteers |
| Bootcamp/apprenticeship placement partners | Apprenti, Ada Developers Academy placement team | Junior talent hungry for portfolio work |

## 4.4 The ask (recruiter-framed)

> "Many of your candidates are between contracts and want real portfolio work. Seattle GiveCamp is a one-weekend, nonprofit-focused hackathon — a perfect way for them to keep skills sharp, network with local tech leaders, and add a shipped project to their résumé. Would you share the link with your bench?"

Both asks in one email: **(a)** recruiters share internally; **(b)** recruiters/candidates sign up themselves. Tracked link:
`https://givebutter.com/WlAKAi?utm_source=staffing&utm_medium=email&utm_campaign=volunteer2026&utm_content=<agency-slug>`

# 5. Component Specifications

## 5.1 Scraper extensions (`Consulting/` reused)

- Add staffing category URLs to the Clutch scraper config (e.g. `/recruiting/seattle`, `/staffing/seattle`; verify slugs via `sitemap.xml` as done for PRD #8).
- New lightweight parse for listicle pages → `Consulting/data/staffing_raw.csv`.
- Keep politeness rules: real Chrome + CDP for hostile sites, ≥1 s delay, stop-on-CAPTCHA.

## 5.2 Registry

- Dedupe key: **normalized domain** (same as PRD #8), secondary `name`.
- New Google Sheet tab (recommend a **separate sheet/tab `Staffing Agencies`** to avoid mixing with consulting rows): `agency, website, segment, contact_name, contact_title, email, email_status, send_status, tracked_link, source(s), city, notes`.

## 5.3 Email resolution (`Consulting/resolve_emails.py` reused)

1. Agency "team"/"contact" page → `mailto:` + named recruiters.
2. Fallback validated patterns: `info@`, `hello@`, `jobs@` — **MX-checked** before marking resolved.
3. LinkedIn only as a last, multi-day, manual step.
4. Unresolved → manual review; never sent.

## 5.4 GMailer integration

- New profile `GMailer/.env.staffing` (copy of `.env.consulting` structure): `GOOGLE_SHEET_NAME=Staffing Agencies`, `OUTREACH_TRACKING_TAB=Staffing Tracking`, `EMAIL_HTML_FILE=staffing.html`, `FILTER=FALSE`, 600 s floor.
- New template `GMailer/email/staffing.html` (recruiter-framed copy, short, one CTA).
- Sheet must expose `Name` + `Email` columns.
- **Human gate:** first batch (10) → Mike review → approve → send with `--limit`.

# 6. Non-Functional Requirements

| Category | Requirement |
| -------- | ----------- |
| Politeness | ≥1 s delay, real UA, robots.txt, no auth bypass, stop-on-block |
| Data hygiene | Public listings only; domain dedupe; no candidate-data requests |
| Compliance | GMailer ≥600 s floor; one email per agency |
| Idempotency | `email_status` / `send_status` prevent double-send |
| Segment safety | Design/creative agencies get design-framed copy |
| Privacy | Named recruiter emails used for this campaign only |

# 7. Implementation Phases

| Phase | Deliverable | Exit criteria |
| ----- | ----------- | ------------- |
| 1. Discovery | `staffing_raw.csv` | ≥60 agencies, ≥90% with website |
| 2. Registry + dedupe | `Staffing Agencies` tab | 0 duplicate domains |
| 3. Email resolution | `email` populated | ≥40 resolved |
| 4. Copy + profile | `.env.staffing` + `staffing.html` | Mike approves first batch |
| 5. Send + track | sends logged | 100% of resolved sent; attribution live |

# 8. Open Questions

- Do we want a **separate sheet** for staffing, or a `segment=staffing` column in the consulting sheet? (Spec leans separate tab — cleaner copy variants.)
- Creative agencies (Creative Circle, Aquent) — same email or a design-specific variant?
- Should we offer agencies **named recognition** ("recruiting partner") as an incentive to share?
- Is `jobs@` acceptable when no recruiter name is found, or named-only?

# 9. Risks

| Risk | Mitigation |
| ---- | ---------- |
| Recruiters see it as recruiting spam | Lead with candidate benefit (portfolio/networking), one clear ask, no attachments |
| Low named-recruiter resolution | Validated inbox fallback; multi-day LinkedIn supplement |
| Scraping blocks (Clutch/Glassdoor) | Real-Chrome + politeness, stop-on-block, manual listicles |
| Mixing audiences dilutes copy | Dedicated `staffing.html` + segment variants |
| Perceived as soliciting candidate data | Never request candidate lists; only ask to forward a public link |

---

> **Completion rule:** when this PRD is complete (implemented and verified), move this file into `docs/prds/completed/`.

_- End of Document -_
