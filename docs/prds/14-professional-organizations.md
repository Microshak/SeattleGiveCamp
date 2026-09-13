**SEATTLE GIVECAMP**

**Professional Organization & Association Outreach**

_Product Requirements Document_

Version 0.1 — Draft

Author: Mike (Volunteer & Fundraising Lead)

| **Status** | **Version** | **Last Updated** | **Classification** |
| ---------- | ----------- | ---------------- | ------------------ |
| Draft      | 0.1         | 2026-09-11       | Internal           |

> Parent PRD: `docs/prds/0-volunteer-channel-campaign.md`. Complements PRD #1 (Meetup groups) by targeting **formal professional associations** — bodies with member lists, newsletters, job boards, and chapters we can ask to share the ask.

# 1. Executive Summary

Meetups (PRD #1) reach people who show up to a monthly talk. **Professional organizations** reach the same kind of practitioner through a *formal channel* — a newsletter, a Slack/Discord, a job board, a student-chapter network — usually run by a volunteer who is personally motivated to share community opportunities. One email to a chapter's comms lead can reach hundreds of developers, designers, PMs, BAs, and data folks.

This PRD builds a **registry of professional organizations and associations with a Puget Sound presence** across the GiveCamp skill areas (software, design, PM, data, civic tech, diversity-in-tech), then reaches them through a mix of (a) GMailer email to the chapter contact and (b) a request to share with their members. Where the org is really a *Meetup group*, it routes to PRD #1 instead.

# 2. Background & Problem Statement

## 2.1 Current Situation

- The campaign covers **informal** communities (Reddit, Discord, Meetup) and **institutional** ones (universities, companies, sponsors). It does **not** cover **professional associations** — ACM/IEEE chapters, design guilds, PM/BA institutes, civic-tech brigades, and diversity-in-tech orgs.
- These orgs often have exactly the audiences we're short on: **designers** (AIGA, UXPA, IxDA), **PM/BA** (PMI, IIBA), **data** (local data-science groups), and **underrepresented technologists** (BTech, Latinxs in Tech, SWE, NSBE, SHPE student chapters).
- They also have **student chapters** at the very colleges PRD #12 targets — a clean second touch that doesn't duplicate the department email.
- Many publish a **newsletter submission or "share with members"** process. That's a formal, legitimate, high-reach ask.

## 2.2 Constraints

- **Identify the right contact.** Generic `info@` is weak; the chapter chair / comms lead / newsletter editor is the target.
- **Some orgs are Meetup groups in disguise.** Dedupe against PRD #1 so we don't double-touch via two systems.
- **National bodies vs. local chapters.** Target the *local chapter*; national HQ rarely forwards to Seattle.
- **No paid membership scraping.** Public chapter pages + public newsletters only; no login-walled member directories.
- **GMailer ≥600 s floor** for the email channel; in-platform posts/DMs follow the same human review gate as PRD #1.

# 3. Goals & Success Metrics

## 3.1 Goals

- Registry of **≥40 Puget Sound professional organizations** mapped to GiveCamp skill buckets.
- Reach ≥25 orgs via email; get ≥5 to share with members.
- **Explicitly open the design / PM / BA / data channels** that current outreach misses.
- Recruit from underrepresented-in-tech orgs to broaden the volunteer base.

## 3.2 Success Metrics

| Metric | Target | Notes |
| ------ | ------ | ----- |
| Orgs in registry | ≥40 | Puget Sound presence |
| Contacts resolved | ≥25 | Named comms/chapter lead preferred |
| Emails/submissions sent | 100% of resolved | GMailer + newsletter forms |
| Orgs that share with members | ≥5 | Ask them to forward (tracked link) |
| Signups attributed | ≥10 | `utm_source=org` + `utm_content=<org-slug>` |

# 4. Approach

## 4.1 Pipeline Overview

```
Discovery                     Registry                   Delivery
─────────                     ────────                   ────────
Skill-bucket sweep (below) ──┐  ┌───────────────┐       ┌── GMailer email
National org local chapters ──┼─►│ Google Sheet  │──────►├── Newsletter submission
LinkedIn org pages          ──┤  │ "Professional │       └── Human post/DM
Event/conference orgs       ──┘  │  Orgs"        │            (platform rules)
                                  │ deduped vs     │
                                  │ PRD #1 meetups │              ▼
                                  └───────┬───────┘         signup (utm)
                                          │
                                 contact resolution
                                 (chapter lead / editor)
```

## 4.2 Org buckets + seed targets

| Bucket | Seed organizations (Puget Sound / WA chapters) |
| ------ | ---------------------------------------------- |
| Software / engineering | ACM Seattle chapter, **IEEE Seattle Section**, Seattle Software Crafters, DevOps Seattle (non-Meetup angle) |
| **Design / UX** | **AIGA Seattle**, **UXPA Seattle**, **IxDA Seattle**, Seattle Design Community, Cascadia Design (student chapters: CORELAB? check) |
| **PM / BA** | **PMI Puget Sound**, **IIBA Puget Sound (Greater Seattle BA)**, Agile/Scrum user groups, Product Tank Seattle |
| **Data / analytics** | Seattle Data Science (formal org + Meetup), PyData Seattle, Women in Data Science (WiDS) Seattle |
| Civic / social-good tech | **Open Seattle / Code for America brigade**, DemocracyLab PNW, Seattle Tech 4 Housing |
| **Diversity in tech** | **Blacks in Technology – Seattle**, **Latinxs in Tech Seattle**, /dev/color Seattle, Girls Who Code (Seattle), ChickTech (PNW), Women Who Code Seattle, Techqueria PNW |
| Student professional chapters | **SWE** (Society of Women Engineers) chapters, **NSBE**, **SHPE**, ACM-W / WiCS at UW & regional colleges |
| Technical writing / content | STC Puget Sound (technical communicators) |
| Quality / QA | Seattle QA meetup/org, AST (Association for Software Testing) PNW |

**Cross-check rule:** if an org's *only* channel is a Meetup group, hand it to PRD #1 and do not double-list.

## 4.3 Contact resolution

1. Public chapter page → chair / communications lead / newsletter editor email.
2. Newsletter/contact submission form where published (record URL in `target_url`).
3. LinkedIn chapter/org page → message the admin (manual, ≤1 short session/day).
4. Fallback: validated `info@` / `contact@` only if no named lead exists.

## 4.4 Copy variants (three tones)

| Variant | Audience | Angle |
| ------- | -------- | ----- |
| `org-practitioner` | ACM/IEEE/data/civic | "Our members' skills map directly to nonprofit needs; here's a one-line blurb to share" |
| `org-design` | AIGA/UXPA/IxDA | "Nonprofits need designers; one weekend, real projects, portfolio material" |
| `org-pmba` | PMI/IIBA/Agile | "PM/BA skills are the scarcest thing at a hackathon — we need project leads" |
| `org-diversity` | BTech, Latinxs in Tech, SWE, NSHE, SHPE | Inclusive invitation; emphasize mentorship + community impact |

Each carries a **paste-ready blurb + tracked link** the org can drop into their newsletter/Slack:
`https://givebutter.com/WlAKAi?utm_source=org&utm_medium=email&utm_campaign=volunteer2026&utm_content=<org-slug>`

# 5. Component Specifications

## 5.1 Registry (Google Sheet tab `Professional Orgs`)

| Col | Field |
| --- | ----- |
| A | `org` |
| B | `bucket` (software, design, pmba, data, civic, diversity, student, writing, qa) |
| C | `chapter_url` |
| D | `contact_name` |
| E | `contact_title` |
| F | `email` |
| G | `share_channel` (email / newsletter / Slack / form / LinkedIn) |
| H | `target_url` |
| I | `copy_variant` |
| J | `tracked_link` |
| K | `email_status` |
| L | `send_status` |
| M | `notes` |

## 5.2 GMailer integration

- New profile `GMailer/.env.orgs`: `GOOGLE_SHEET_NAME=Professional Orgs`, `OUTREACH_TRACKING_TAB=Orgs Tracking`, `EMAIL_HTML_FILE=orgs.html`, `FILTER=FALSE`, 600 s floor.
- New templates per variant (`orgs.html`, `orgs-design.html`, `orgs-diversity.html`), each ending with a copy-paste blurb for the org's own newsletter/Slack.
- **Human gate:** first batch (10) → Mike review → approve → send.

## 5.3 Newsletter submissions (non-GMailer)

Some orgs take news through a **form**, not email. Those become a small runbook (like `POSTING.md`): URL, fields, blurb, status. Optional stretch: reuse `FormFillerouter` for allowed form-based submissions.

# 6. Non-Functional Requirements

| Category | Requirement |
| -------- | ----------- |
| No double-touch | Dedupe against PRD #1 Meetup registry |
| Contact quality | Named lead preferred; validated inbox fallback |
| Compliance | GMailer ≥600 s floor; respect each org's submission rules |
| Idempotency | `email_status` / `send_status` |
| Inclusion | Diversity-org copy reviewed by Mike for tone |
| Data hygiene | Public org contacts only; no member-list scraping |

# 7. Implementation Phases

| Phase | Deliverable | Exit criteria |
| ----- | ----------- | ------------- |
| 1. Bucket sweep | `Professional Orgs` tab seeded | ≥40 orgs across ≥6 buckets |
| 2. Dedupe vs. PRD #1 | cross-check done | 0 orgs that are Meetup-only |
| 3. Contact resolution | `email` / `contact_name` populated | ≥25 resolved |
| 4. Copy + profile | `.env.orgs` + templates | Mike approves first batch |
| 5. Send + submit | emails + newsletter forms logged | ≥25 reached; ≥5 share commitments |
| 6. Track | attribution live | `utm_source=org` reported |

# 8. Open Questions

- Do we treat org **Slack/Discord invites** as a channel (join + post) or just email the admins?
- Who owns the diversity-org outreach tone review — Mike, or a volunteer with lived experience?
- Should student professional chapters (SWE/NSBE/SHPE) be handled here or inside PRD #12 (colleges)?
- Do any of these orgs charge for newsletter placement? (Budget question for sponsorship.)

# 9. Risks

| Risk | Mitigation |
| ---- | ---------- |
| Org contact is a black-hole `info@` | Named-lead resolution; newsletter form as alternate path |
| Double-touch with Meetup channel | Explicit dedupe against PRD #1 |
| Orgs won't forward to members | Give paste-ready blurb + tracked link; make it zero-effort |
| Wrong-org national-vs-chapter targeting | Target local chapters only; log chapter URL |
| Tone misstep with diversity orgs | Human review; inclusive framing; no tokenizing language |

---

> **Completion rule:** when this PRD is complete (implemented and verified), move this file into `docs/prds/completed/`.

_- End of Document -_
