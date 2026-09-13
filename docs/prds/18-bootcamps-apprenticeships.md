**SEATTLE GIVECAMP**

**Coding Bootcamps, Apprenticeships & Career-Changers**

_Product Requirements Document_

Version 0.1 — Draft

Author: Mike (Volunteer & Fundraising Lead)

| **Status** | **Version** | **Last Updated** | **Classification** |
| ---------- | ----------- | ---------------- | ------------------ |
| Draft      | 0.1         | 2026-09-11       | Internal           |

> Parent PRD: `docs/prds/0-volunteer-channel-campaign.md`. Sibling of `17-community-colleges.md` (2-yr schools) and `12-college-department-outreach.md` (4-yr depts). Bootcamps/apprenticeships are a **separate audience**: short, intense, job-outcome-driven programs full of career-changers who need portfolio proof.

# 1. Executive Summary

Bootcamp and apprenticeship students are career-changers. They left another field, are deep in an intensive program, and are **acutely aware they lack real-world projects** to show employers. A single weekend shipping a real nonprofit product — with a team, an actual client, and a shipped artifact — is exactly the gap they're trying to fill. They also often need **project experience for graduation placement** and are highly responsive to a well-framed ask.

Targets: **Ada Developers Academy**, **Code Fellows**, **Galvanize (Seattle)**, **Flatiron School (Seattle)**, **Apprenti**, plus regional programs (Epicodus, LaunchCode-style apprenticeships, and any local workforce bootcamps).

This PRD specifies outreach to the **program's career-services / industry-relations staff** (who curate projects and placement) *and* to students themselves, through the same discovery → registry → GMailer pipeline used elsewhere.

# 2. Background & Problem Statement

## 2.1 Current Situation

- PRD #12 mentions bootcamps only in passing (as part of "other schools"). They are a distinct audience with a distinct pitch.
- PRD #13 mentions Apprenti as an "apprenticeship placement partner" from the *staffing* angle; this PRD treats bootcamps/apprenticeships from the **student/pipeline** angle.
- Bootcamp grads are **portfolio-poor but motivated** — the single best-fitting volunteer profile for a "build something real in a weekend" event.
- Career-services staff at these programs constantly look for **real projects for students** and warm partner relationships — a natural partner, not a cold lead.

## 2.2 Constraints

- **Small number of target orgs.** This is high-touch, not high-volume — ~10–20 programs, each worth real effort.
- **Cohort timing.** Programs run in cohorts; timing outreach to an active cohort maximizes response and avoids reaching an empty window.
- **Compliance with student data.** Contact staff and public cohort channels only; never scrape student PII.
- **Placement sensitivity.** Frame as "project experience + portfolio," not "free labor." Some programs have rules about unpaid work — confirm with career services rather than pitching students directly if required.
- **GMailer ≥600 s floor** where email is used.

# 3. Goals & Success Metrics

## 3.1 Goals

- Registry of **≥12 bootcamps/apprenticeship programs** with a staff contact + cohort timing.
- Partner with **≥3 programs** to offer GiveCamp as a project/portfolio opportunity to their students.
- Recruit career-changer volunteers **and** their instructors/mentors (many are senior devs).
- Reach students through program-approved channels (Slack/cohort list), not scraped lists.

## 3.2 Success Metrics

| Metric | Target | Notes |
| ------ | ------ | ----- |
| Programs in registry | ≥12 | Puget Sound + remote PNW |
| Staff contacts resolved | ≥10 | Career services / industry relations |
| Programs that share with a cohort | ≥3 | Email/Slack/announcement |
| Signups attributed | ≥10 | `utm_source=bootcamp` |
| Mentors/instructors recruited | ≥3 | Bonus high-value volunteers |

# 4. Approach

## 4.1 Pipeline Overview

```
Discovery                 Registry                Partnership            Delivery
─────────                 ────────                ───────────            ────────
Bootcamp list      ──┐    ┌──────────────┐       Career services  ──►   program shares
Apprenticeships    ──┼──► │ Google Sheet │ ────► intro email            with cohort
Workforce boards   ──┤    │ "Bootcamps"  │       (project partner      (approved channel)
Local programs     ──┘    │ deduped      │        angle)                      │
                          └──────────────┘                                  ▼
                                                                      signup (utm)
```

## 4.2 Target programs (seed list)

| Program | Type | Notes |
| ------- | ---- | ----- |
| **Ada Developers Academy** | Bootcamp (women/non-binary) | Strong mission alignment; Seattle HQ |
| **Code Fellows** | Bootcamp | Seattle; multiple tracks (dev, ops) |
| **Galvanize (Seattle)** | Bootcamp | Software engineering + data |
| **Flatiron School (Seattle)** | Bootcamp | Software engineering |
| **Apprenti** | Registered apprenticeship | Tech apprenticeships across WA |
| Epicodus (remote/Portland) | Bootcamp | Remote-friendly |
| Regional workforce boards | Workforce | e.g. Workforce Development Council of Seattle-King County |
| UW/college **continuing-ed** bootcamps | Bootcamp | Ties to PRD #12/#17 |
| Google/Community college IT certs | Cert programs | Entry-level IT volunteers |

Verify each program is **currently operating** before outreach (the bootcamp market has churned).

## 4.3 Copy angles

| Variant | Audience | Angle |
| ------- | -------- | ----- |
| `bootcamp-staff` | Career services / industry relations | "A real project for your students' portfolios; partner with a nonprofit-focused event" |
| `bootcamp-student` | Active cohort (via program) | "Ship a real product in a weekend; leave with a portfolio piece and references" |
| `apprentice` | Apprenticeship program | "Hands-on project experience alongside senior mentors" |
| `bootcamp-mentor` | Instructors/alumni | "Mentor a team for a weekend; give back and meet local tech leaders" |

Tracked link: `https://givebutter.com/WlAKAi?utm_source=bootcamp&utm_medium=email&utm_campaign=volunteer2026&utm_content=<program-slug>`

# 5. Component Specifications

## 5.1 Discovery (lightweight, mostly manual)

- Seed list from research (above) + Google "Seattle coding bootcamp" results + workforce board directories.
- Scrape each program's **public "contact"/"careers team" page** for staff email.
- Record **cohort cadence** (start/end months) in `notes` to time the ask.
- Politely scrape only; public pages; no cohort-data access.

## 5.2 Registry (Google Sheet tab `Bootcamps`)

| Col | Field |
| --- | ----- |
| A | `program` |
| B | `type` (bootcamp, apprenticeship, workforce, cert) |
| C | `website` |
| D | `contact_name` |
| E | `contact_title` (career services, industry relations) |
| F | `email` |
| G | `cohort_cadence` (e.g. "8-week, starts Jan/Mar/Jun/Sep") |
| H | `share_channel` (cohort Slack, email list, announcement) |
| I | `copy_variant` |
| J | `tracked_link` |
| K | `email_status` |
| L | `send_status` |
| M | `partnered` (agreed to share/partner) |
| N | `notes` |

## 5.3 GMailer integration

- New profile `GMailer/.env.bootcamp`: `GOOGLE_SHEET_NAME=Bootcamps`, `OUTREACH_TRACKING_TAB=Bootcamp Tracking`, `EMAIL_HTML_FILE=bootcamp.html`, `FILTER=FALSE`, 600 s floor.
- Low volume — expect to send **manually/personally** rather than batch for some programs. GMailer where appropriate.
- **Human gate** obviously applies.

# 6. Non-Functional Requirements

| Category | Requirement |
| -------- | ----------- |
| High-touch | Treat each program as a partnership, not a blast |
| Timing | Align sends with active cohorts; record cadence |
| Privacy | Staff/public contacts only; never scrape student PII |
| Compliance | Confirm program rules on unpaid student work before student-facing asks |
| Idempotency | `email_status` / `send_status` / `partnered` |
| Reuse | Share cohort-timing data with PRD #13 (staffing) where relevant |

# 7. Implementation Phases

| Phase | Deliverable | Exit criteria |
| ----- | ----------- | ------------- |
| 1. Verify program list | `Bootcamps` tab | ≥12 active programs |
| 2. Contact resolution | staff emails | ≥10 resolved |
| 3. Partnership intro | emails sent | 100% contacted |
| 4. Cohort share | `partnered` set | ≥3 programs share with a cohort |
| 5. Track | attribution live | `utm_source=bootcamp` reported |

# 8. Open Questions

- Do we approach bootcamps as a **project partner** (their students get a real client) or a **volunteer source** first? (Spec: partnership framing.)
- Any program with rules against unpaid student work — do we offer a **stipend/nothing-but-portfolio** framing?
- Is Apprenti better handled here (student pipeline) or in PRD #13 (staffing partner)? (Spec: here for students, #13 for recruiters.)
- Do we want a **standing GiveCamp project** that bootcamp capstones can adopt each cohort?

# 9. Risks

| Risk | Mitigation |
| ---- | ---------- |
| Program has shut down | Verify active status before outreach |
| Cohort timing misses | Record cadence; send before cohort start |
| Placement rules block student asks | Route through career services; confirm rules |
| Framed as free labor | Lead with portfolio/experience; partner framing |
| Very low volume | High-touch, personal emails; measure quality not count |

---

> **Completion rule:** when this PRD is complete (implemented and verified), move this file into `docs/prds/completed/`.

_- End of Document -_
