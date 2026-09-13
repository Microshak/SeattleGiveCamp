**SEATTLE GIVECAMP**

**Student Clubs & Campus Organizations**

_Product Requirements Document_

Version 0.1 — Draft

Author: Mike (Volunteer & Fundraising Lead)

| **Status** | **Version** | **Last Updated** | **Classification** |
| ---------- | ----------- | ---------------- | ------------------ |
| Draft      | 0.1         | 2026-09-11       | Internal           |

> Parent PRD: `docs/prds/0-volunteer-channel-campaign.md`. Sibling of `12-college-department-outreach.md` — #12 emails **departments/professors**; this PRD reaches the **student-run clubs** at those same schools (a separate audience and voice). First-wave club emails were sent manually to ~6 groups (see `TODO.md`) — this scales and systematizes it.

# 1. Executive Summary

Student clubs are where the *motivated* students already are. An email to `acm@uw.edu` or a WiCS listserv is read by people who self-selected into tech, show up to events, and want projects for their résumé. Clubs also have their own Discord/Slack and social accounts, which multiply each share.

This PRD builds a **registry of student tech clubs across Puget Sound campuses** — ACM, ACM-W/WiCS, Women in STEM, IEEE student branch, design clubs, game-dev clubs, hackathon clubs, data/DS clubs, and entrepreneurship clubs — and reaches them through a **club-officer email + a platform-appropriate post** (their Discord/Slack, with the officer's blessing). It complements PRD #12 (departments) without duplicating it: #12 asks faculty to tell students; #16 asks **students to tell students**.

# 2. Background & Problem Statement

## 2.1 Current Situation

- `TODO.md` says ~6 student groups were emailed as part of the first layer — but there is **no registry, no status tracking, and no attribution**. We don't know which clubs were contacted or what happened.
- Clubs turn over every year; a 2025 contact list is stale by fall 2026. Officer names/emails change.
- We are **not reaching** design clubs, game-dev clubs, or data clubs at all — only CS-adjacent groups.
- Clubs often have a **Discord/Slack** that is a better channel than email (matches PRD #3's ambient-dev insight).

## 2.2 Constraints

- **Officers are volunteers, not staff.** Messaging must be short, warm, and explicitly easy ("here's a 2-line blurb you can paste to your Discord").
- **Turnover.** Always record `school + club + term`; refresh each fall.
- **No mass scraping of private student data.** Public club page / directory emails only; prefer the club's generic officer inbox (`president@`, `acm@`) over personal student emails.
- **Club rules.** Don't auto-post to a club Discord; ask the officer to post, or get explicit permission first.
- **GMailer ≥600 s floor**; human review gate before the first batch.

# 3. Goals & Success Metrics

## 3.1 Goals

- One registry of **≥60 student clubs across ≥15 campuses**, bucketed by interest.
- Resolve a club officer contact (or club inbox) for ≥50.
- Reach every club with a short email + a paste-ready blurb for their own Discord/Slack.
- Convert club members — individually and as **club teams**.

## 3.2 Success Metrics

| Metric | Target | Notes |
| ------ | ------ | ----- |
| Clubs in registry | ≥60 | ≥15 campuses |
| Contacts resolved | ≥50 | Officer or club inbox |
| Emails sent | 100% of resolved | GMailer `clubs` profile |
| Clubs that share with members | ≥10 | Posted to their Discord/Slack |
| Signups attributed | ≥15 | `utm_source=club` + `utm_content=<school>-<club>` |

# 4. Approach

## 4.1 Pipeline Overview

```
Discovery                       Registry                 Delivery
─────────                       ────────                 ────────
School club directories ──┐      ┌──────────────┐        ┌── Email to club officer
Org listings (site)     ──┼────► │ Google Sheet │ ─────► ├── Paste-ready blurb
Club sites + Discords   ──┤      │ "Student     │        │   for their Discord/Slack
Instagram/social bios   ──┘      │  Clubs"      │        └── (optional) club night
                                 │ deduped      │             visit
                                 └──────┬───────┘
                                        │                  ▼
                               officer contact resolution   signup (utm)
```

## 4.2 Club buckets + seed targets

| Bucket | Clubs to find at each campus | Why |
| ------ | ---------------------------- | --- |
| CS / software | ACM, ACM-W, WiCS, IEEE student branch, competitive programming | Core devs |
| **Women / underrepresented in STEM** | Women in STEM, SWE, NSBE, SHPE, Girls Who Code college loops | Broadens base; strong mission fit |
| **Design / UX** | Design clubs, AIGA student groups, HCI/UX clubs, art + tech | **The gap** — we need designers |
| **Game dev** | Game-dev clubs, DigiPen clubs, IGDA student chapters | Skilled, project-oriented |
| Hackathon clubs | DubHacks organizers, hackathon club, MLH member clubs | Already event-motivated (ties to PRD #15) |
| Data / AI | Data Science club, AI/ML club, kaggle/DS clubs | Data volunteers |
| Entrepreneurship / product | Product club, startup club, PM clubs | PM/BA volunteers |
| Robotics | Robotics club, autonomous groups | Hardware-adjacent, logistics |

Start with the campuses in PRD #12's seed list; add clubs for each.

## 4.3 Contact resolution

1. School **club directory / OrgSync / RSO list** → club name + officer inbox.
2. Club website / Linktree / Instagram bio → contact email (public only).
3. Campus **student involvement office** → directory link if the listing is gated.
4. Fallback: department advisor (ties to PRD #12) who can forward to clubs.
5. Record `term` (e.g. `2026-fall`) so we know when to refresh.

## 4.4 Copy angles

| Variant | Audience | Angle |
| ------- | -------- | ----- |
| `club-dev` | ACM, IEEE, competitive programming | "Ship a real project for a nonprofit in a weekend; great for your portfolio + resumes" |
| `club-design` | Design/HCI/game-art | "Nonprofits need designers; come be the design lead on a real project" |
| `club-women` / `club-diversity` | WiCS, SWE, NSBE, SHPE, Women in STEM | Inclusive invitation; mentorship + impact framing |
| `club-data` | Data/AI clubs | "Apply your data skills to a real nonprofit problem" |
| `club-hackathon` | Hackathon clubs | "Keep building after your hackathon; here's a next event" |

Every message ends with a **paste-ready 2-line blurb + tracked link** the officer can drop straight into their Discord/Slack.

Tracked link: `https://givebutter.com/WlAKAi?utm_source=club&utm_medium=email&utm_campaign=volunteer2026&utm_content=<school>-<club>`

# 5. Component Specifications

## 5.1 Discovery (`Clubs/` — new, or a module of `Colleges/`)

- Seed `Clubs/data/campuses.csv` from PRD #12's school list.
- Per campus, scrape the **student org directory** (many are public: UW RSO directory, college "student clubs" pages) for club name + category + contact.
- Politely scrape club sites/Linktrees for emails. ≥1 s delay, real UA, robots.txt.
- Output `Clubs/data/clubs_raw.csv`.

## 5.2 Registry (Google Sheet tab `Student Clubs`)

| Col | Field |
| --- | ----- |
| A | `school` |
| B | `club` |
| C | `bucket` (dev, design, diversity, game, hackathon, data, product, robotics) |
| D | `term` (e.g. 2026-fall) |
| E | `contact_name` |
| F | `contact_title` (president, vice president, advisor) |
| G | `email` |
| H | `discord_or_slack` (URL if public) |
| I | `copy_variant` |
| J | `tracked_link` |
| K | `email_status` |
| L | `send_status` |
| M | `shared` (posted to their community?) |
| N | `notes` |

Dedupe key: **club email**; secondary `school + club`.

## 5.3 GMailer integration

- New profile `GMailer/.env.clubs`: `GOOGLE_SHEET_NAME=Student Clubs`, `OUTREACH_TRACKING_TAB=Clubs Tracking`, `EMAIL_HTML_FILE=clubs.html`, `FILTER=FALSE`, 600 s floor.
- Templates per variant (`clubs.html`, `clubs-design.html`).
- **Human gate:** first batch (10) → Mike review → send.
- Optional: a `clubs-POSTING.md` runbook for posting in club Discords **only with permission**.

# 6. Non-Functional Requirements

| Category | Requirement |
| -------- | ----------- |
| Tone | Warm, student-to-student; short; must include paste-ready blurb |
| Freshness | `term` recorded; refresh officer list each fall |
| Privacy | Public club contacts only; no personal student data harvesting |
| Politeness | ≥1 s delay, robots.txt, no auth-walled directories |
| Compliance | GMailer ≥600 s floor; no auto-posting to club Discords without permission |
| Idempotency | `email_status` / `send_status`; don't re-email the same officer in the same term |

# 7. Implementation Phases

| Phase | Deliverable | Exit criteria |
| ----- | ----------- | ------------- |
| 1. Campus seed + discovery | `clubs_raw.csv` | ≥15 campuses |
| 2. Registry + dedupe | `Student Clubs` tab | ≥60 clubs |
| 3. Contact resolution | `email` populated | ≥50 resolved |
| 4. Copy + profile | `.env.clubs` + templates | Mike approves first batch |
| 5. Send + share | sends + `shared` logged | 100% sent; ≥10 clubs shared |
| 6. Track | attribution live | `utm_source=club` reported |

# 8. Open Questions

- Are the **~6 groups emailed in the first wave** recorded anywhere, so we don't repeat them?
- Is there an existing `Clubs/` list, or do we start fresh from directories?
- Do we want to offer clubs a **"club table"** at the event for visibility?
- Should the diversity-focused clubs (`club-diversity`) copy be reviewed for tone like PRD #14?
- Which campuses have a **public** club directory vs. needing the involvement office?

# 9. Risks

| Risk | Mitigation |
| ---- | ---------- |
| Officer emails stale by fall | Record `term`; refresh; fall back to club inbox |
| Officers ignore cold emails | Include paste-ready blurb; ask for a share, not effort |
| Posting in club Discord gets flagged | Ask permission first; human-only posts |
| Duplicate with PRD #12 department email | Different audience + copy; dedupe by contact email |
| Design/game clubs feel the ask isn't for them | Dedicated `club-design` variant |
| Not re-reaching last year's clubs | Merge prior contact list; mark `already_contacted` |

---

> **Completion rule:** when this PRD is complete (implemented and verified), move this file into `docs/prds/completed/`.

_- End of Document -_
