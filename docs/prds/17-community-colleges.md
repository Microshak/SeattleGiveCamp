**SEATTLE GIVECAMP**

**Community & Technical Colleges**

_Product Requirements Document_

Version 0.1 — Draft

Author: Mike (Volunteer & Fundraising Lead)

| **Status** | **Version** | **Last Updated** | **Classification** |
| ---------- | ----------- | ---------------- | ------------------ |
| Draft      | 0.1         | 2026-09-11       | Internal           |

> Parent PRD: `docs/prds/0-volunteer-channel-campaign.md`. Carves out the **2-year / technical college** audience from `12-college-department-outreach.md`. PRD #12 covers 4-year university departments; **this PRD is dedicated to community & technical colleges** because the audience, programs, and copy are materially different.

# 1. Executive Summary

Community and technical colleges are the **most under-contacted, highest-underdog-opportunity** audience in our campaign. They serve career-focused, often non-traditional students — working adults, career-changers, first-generation students — enrolled in **practical IT, web development, data, graphic design, and business/MIS** programs. Their students need *portfolio work and real projects* more than the average 4-year student, and their instructors are usually the ones with industry ties and a mandate to place students.

These schools are also **numerous, local, and easy to reach**: Bellevue College, Seattle Central, North Seattle, Shoreline, Edmonds, Cascadia, Lake Washington Institute of Technology, Green River, Renton Technical, Highline, South Seattle, Pierce, Tacoma CC, Clover Park, Olympic, Clark, Bates, Bellingham Tech, and more.

This PRD specifies discovery (programs + program coordinators), a registry, and GMailer delivery with **community-college-specific copy** — while reusing PRD #12's scraping/registry machinery to avoid building a second pipeline.

# 2. Background & Problem Statement

## 2.1 Current Situation

- PRD #6 emailed 6 **university** career centers. PRD #12 targets **4-year university departments**.
- **No community or technical college has ever been contacted.** Yet Bellevue College, Seattle Central, and North Seattle all run strong IT/design programs, and LWTech/Renton Tech/Bates are *explicitly vocational*.
- These schools tend to advertise public program pages and advisor emails, so discovery is comparatively easy.
- Their students are frequently **job-focused**: GiveCamp's "real project + portfolio + networking" pitch lands harder here than anywhere.

## 2.2 Constraints

- **Different structure.** Programs sit under "Workforce/Continuing Ed" or "Business & IT" divisions, not "Computer Science." Search for *program* names, not department names.
- **Different copy.** Avoid university-framing ("your students' capstone"); use "your students' portfolio / job readiness."
- **Quarter system timing.** Fall quarter starts late September; program contacts may be busy. Send early, or route through Workforce/Continuing Ed.
- **Same etiquette as #12.** Public pages only, ≥1 s delay, robots.txt, no auth bypass, stop-on-block.
- **Don't duplicate PRD #12.** This is the 2-year bucket only; 4-year schools stay in #12.

# 3. Goals & Success Metrics

## 3.1 Goals

- Registry of **≥20 community/technical colleges** with relevant programs and a named contact.
- Reach instructors/program coordinators, not just central advising inboxes.
- Add **design + IT/data** students from this audience.
- Reuse PRD #12's scraper/registry (filtered to 2-year schools).

## 3.2 Success Metrics

| Metric | Target | Notes |
| ------ | ------ | ----- |
| Colleges in registry | ≥20 | Puget Sound first |
| Program contacts resolved | ≥40 | ≥2 programs per school where possible |
| Emails sent | 100% of resolved | GMailer `college`/`cc` profile |
| Reply rate | ≥8% | Instructor replies are common |
| Signups attributed | ≥10 | `utm_source=college&utm_content=<school>-<program>` |

# 4. Approach

## 4.1 Pipeline Overview

```
Discovery (reuse Colleges/ from #12)        Registry              Delivery
──────────────────────────────────         ────────              ────────
2-year school seed ──┐                     ┌──────────────┐      GMailer
  │                  │                     │ Google Sheet │      (`cc`/`college`
  ▼                  ├───────────────────► │ "Colleges"   │ ───►  profile)
Program pages        │                     │ deduped by   │      CC-specific copy
(IT, web dev, data,  │                     │ email        │      + tracked link
 graphic design,     │                     └──────┬───────┘           │
 business/MIS,       │                            │                   ▼
 continuing ed)      │                  coordinator resolution    signup (utm)
  ▼                  │
Program advisor /    ─┘
instructor directory
```

## 4.2 Target schools (seed list)

| Group | Schools |
| ----- | ------- |
| Bellevue / Eastside | **Bellevue College**, Lake Washington Institute of Technology, Cascadia College |
| Seattle | **Seattle Central**, North Seattle, South Seattle, Seattle Vocational Institute |
| North | Shoreline CC, Edmonds College, Everett CC, Bellingham Technical |
| South / Kent / Tacoma | Green River, Renton Technical, Highline, Pierce (Steilacoom/Puyallup), Tacoma CC, Clover Park |
| Peninsula / West | Olympic College (Bremerton), Bates Technical |
| South WA | Clark College (Vancouver) |

## 4.3 Programs to find at each (the checklist)

| Bucket | Program names to look for | Why |
| ------ | ------------------------- | --- |
| IT / software | Information Technology, Programming, Web Development, Software Development, Computer Science transfer | Core devs |
| **Web / digital media** | Web Design, Digital Media, Multimedia, Web Development | Dev + design hybrids |
| **Design** | Graphic Design, Visual Communications, Digital Arts | **Design gap** |
| **Business / MIS** | Business Information Technology, Information Systems, Project Management, Business Administration | PM/BA volunteers |
| Data | Data Analytics, Business Intelligence, Database | Data volunteers |
| Workforce / Continuing Ed | Short-term IT / cert programs, tech bootcamps | Fast, job-focused volunteers |
| Transfer programs | CS transfer track (students heading to UW/4-yr) | Motivated, advanced |

## 4.4 Copy angles

| Variant | Audience | Angle |
| ------- | -------- | ----- |
| `cc-it` | IT/programming/web instructors | "Real project for your students' portfolio; industry networking; résumé line" |
| `cc-design` | Graphic/digital media instructors | "Nonprofits need designers — be the design lead for a weekend" |
| `cc-business` | Business/MIS/PM instructors | "Project management + analysis experience on a live nonprofit project" |
| `cc-workforce` | Workforce/Continuing Ed coordinators | "Job-ready experience and industry connections for your students" |

Tracked link: `https://givebutter.com/WlAKAi?utm_source=college&utm_medium=email&utm_campaign=volunteer2026&utm_content=<school>-<program>`

# 5. Component Specifications

## 5.1 Discovery (reuse `Colleges/`)

- Add a `school_type=community|technical` column to `Colleges/data/schools.csv`.
- The PRD #12 scraper runs against 2-year program pages with a **program keyword set** (IT, web, digital media, graphic design, business IT, data, continuing ed) instead of department keywords.
- Output rows tagged `audience=cc` so the copy variant is selected automatically.

## 5.2 Registry (extend the PRD #12 sheet tab)

Add to the existing `College Outreach` tab rather than a new sheet:
`school_type` (4yr | community | technical), `program`, `audience` (uni | cc).

## 5.3 GMailer integration

- Reuse PRD #12's profile but add a **`cc` template set**, or a dedicated `GMailer/.env.cc`:
  `GOOGLE_SHEET_NAME=College Outreach`, `OUTREACH_TRACKING_TAB=College Tracking`, `EMAIL_HTML_FILE=cc.html`, `FILTER=FALSE`, 600 s floor.
- **Human gate:** first batch (10) → Mike review → send.

# 6. Non-Functional Requirements

| Category | Requirement |
| -------- | ----------- |
| No duplication with #12 | 2-year schools only here; 4-year in #12; dedupe by email |
| Politeness | ≥1 s delay, robots.txt, public pages only |
| Tone | Job/portfolio framing, not "capstone"; inclusive of non-traditional students |
| Compliance | GMailer ≥600 s floor |
| Idempotency | `email_status` / `send_status` |
| Timing | Send at fall-quarter start; note quarter-system calendar |

# 7. Implementation Phases

| Phase | Deliverable | Exit criteria |
| ----- | ----------- | ------------- |
| 1. School seed | `schools.csv` 2-year rows | ≥20 schools |
| 2. Program discovery | program rows | ≥40 program targets |
| 3. Contact resolution | `email` populated | ≥40 resolved |
| 4. Copy + profile | `cc.html` variants | Mike approves first batch |
| 5. Send + track | sends logged | 100% sent; attribution live |

# 8. Open Questions

- Do we target **program instructors** or **Workforce/Continuing Ed coordinators** first? (Spec leans: try instructors, fall back to Workforce.)
- Should this be a separate sheet from PRD #12, or the same tab with a `school_type` column? (Spec: same tab.)
- Does `college.html`'s existing copy already fit CC students, or do we need `cc.html`?
- Are there **CC-specific associations** (e.g. WA state workforce boards) worth a single share?

# 9. Risks

| Risk | Mitigation |
| ---- | ---------- |
| Program structure varies wildly | Keyword-based program discovery + manual review |
| Contacts busy at quarter start | Send early; use Workforce/Continuing Ed as alternative |
| Overlap/duplication with PRD #12 | `school_type` filter + email dedupe |
| University-framed copy lands wrong | Dedicated `cc-*` variants, job/portfolio tone |
| Low reply from central advising | Target named program instructors |

---

> **Completion rule:** when this PRD is complete (implemented and verified), move this file into `docs/prds/completed/`.

_- End of Document -_
