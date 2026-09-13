**SEATTLE GIVECAMP**

**College & University Department Outreach (Design / Informatics / MIS / CS)**

_Product Requirements Document_

Version 0.1 — Draft

Author: Mike (Volunteer & Fundraising Lead)

| **Status** | **Version** | **Last Updated** | **Classification** |
| ---------- | ----------- | ---------------- | ------------------ |
| Draft      | 0.1         | 2026-09-11       | Internal           |

> Parent PRD: `docs/prds/0-volunteer-channel-campaign.md`. Builds on `completed/6-university-career-centers.md` (which emailed 6 career centers) by going **wider (more schools)** and **deeper (individual departments + professors)**. Delivery reuses the existing **GMailer** infrastructure.

# 1. Executive Summary

The career-center email (PRD #6) reached the *front desk* of six schools. This PRD targets the **people who actually know the students**: program directors and professors in the departments that produce the skills GiveCamp needs — **software/CS, informatics, information systems (MIS), graphic/visual design, UX/HCDE, and data**.

Two goals:

1. **More colleges** — expand from 6 to the full Seattle-metro / Puget Sound set, including community colleges and bootcamps that have never been contacted (UW Bothell, UW Tacoma, Bellevue College, DigiPen, Lake Washington Institute of Technology, Seattle Central, Edmonds, North Seattle, Cascadia, Green River, Renton Tech, Shoreline, Pierce, Tacoma CC, Clark, …).
2. **More departments per school** — for every school already on our list, find and email the **additional departments** we have not contacted (design, MIS/informatics, data, UX), not just CS/career services.

Everything is discovered by **scraping public `.edu` department/faculty pages** into one registry, then delivered as personalized email via GMailer with a tracked link. Nothing sends without a human review gate.

# 2. Background & Problem Statement

## 2.1 Current Situation

- PRD #6 sent to **6 career-center coordinators**. Great, but career centers batch-forward; they are not the audience with a personal stake.
- GiveCamp needs **coding, data, PM, and design** people. Design and MIS/informatics students are *underserved by every channel we've run* — none of our outreach mentions them, and the current `university.html` copy and `college.html` copy are CS-framed.
- `GMailer/.env.college` + `email/college.html` + a `College` sheet **already exist** and were used for a prior college push — so the send machinery is proven. We need (a) a bigger/better recipient list and (b) department-targeted copy variants.
- There is **no central list** of which departments exist at which school, or who runs them. That discovery is the main work.

## 2.2 Constraints

- **Single operator, short timeline.** Discovery must be scriptable to a "review + approve" workflow.
- **`.edu` scraping etiquette.** Public directory pages only; ≥1 s delay; real User-Agent; respect `robots.txt`; no login-walled content; stop on block. (Same posture as the `Consulting/` scraper — see repo memory: use a **real Chrome** profile, never an automation-stamped browser, where a site is hostile.)
- **Faculty emails are public directory data** but must be used for a single, relevant, non-bulk-feeling ask. No scraping of private/personal data.
- **GMailer floor** — one email per 600 s minimum, always.
- **Dedupe.** A professor must not get 3 identical emails via 3 lists (career center + department + professor list). One human, one message.

# 3. Goals & Success Metrics

## 3.1 Goals

- One deduplicated registry of **WA schools × relevant departments** (CS, informatics, MIS/IS, design/graphic design, UX/HCDE, data) with a named contact or department inbox.
- Reach **≥30 schools** (from 6) and **≥80 departments**.
- Add **design + MIS/informatics** to the recipient set for the first time.
- Convert students/professors into volunteers toward the 251 target.

## 3.2 Success Metrics

| Metric | Target | Notes |
| ------ | ------ | ----- |
| Schools in registry | ≥30 | Seattle metro first, then WA |
| Departments/targets with a contact | ≥80 | Across CS + design + MIS + data + UX |
| Emails sent (departments) | ≥80 | GMailer `university`/`college` profiles |
| Emails sent (professors, sampled) | ≥100 | Not blast — relevant-course instructors |
| Reply rate | ≥8% | Faculty/department inboxes reply better than career centers |
| Signups attributed | ≥15 | `utm_source=university` / `college` + `utm_content=<school>-<dept>` |

# 4. Approach

## 4.1 Pipeline Overview

```
Discovery (scrape public .edu pages)        Registry                 Delivery
──────────────────────────────────         ────────                 ────────
School list (hand-seeded)  ──┐
  │ per school               │              ┌───────────────┐       GMailer
  ▼                          ├────────────► │ Google Sheet  │ ────► profile `college`
Department pages            │              │ "College       │       (CS/design/MIS
  (CS, iSchool, MIS,         │              │  Outreach"    │        copy variants)
   Design, HCDE, Data)       │              │ deduped by    │         + tracked link
  │                          │              │ email         │             │
  ▼                          │              └──────┬────────┘             ▼
Faculty/director directory ──┘                     │               signup (utm)
  (name, title, email, dept)              dedupe vs. PRD #6 list
                                          (never re-email career center)
```

## 4.2 Target schools (seed list — expand as found)

| Tier | Schools |
| ---- | ------- |
| Universities (4-yr) | UW Seattle, **UW Bothell**, **UW Tacoma**, Seattle U, SPU, PLU, WWU, CWU, EWU, WSU (Pullman/Everett/Vancouver/Tri-Cities), Gonzaga, Evergreen, DigiPen, Cornish |
| Community / technical colleges | **Bellevue College**, **Seattle Central**, North Seattle, Shoreline, Edmonds, Cascadia, Lake Washington Institute of Technology, Green River, Renton Technical, Highline, South Seattle, Pierce (Fort Steilacoom/Puyallup), Tacoma CC, Clover Park, Olympic, Clark, Columbia Basin, Wenatchee Valley, Bates, Bellingham Tech |
| Bootcamps / apprenticeships | Ada Developers Academy, Code Fellows, Galvanize (Seattle), Flatiron School (Seattle), Apprenti, Epicodus (Portland/remote) |

Bold = explicitly requested by the team or never contacted.

## 4.3 Departments to find at *every* school (the "which department" checklist)

For each school, attempt to locate and record each of these that exists:

| Bucket | Department / program names to look for | Why it matters |
| ------ | ------------------------------------- | -------------- |
| Engineering / CS | Computer Science, Software Engineering, Computer Engineering, CSS/CSSE | Core dev volunteers |
| **Informatics / iSchool** | Informatics, Information School, Information Science, Human-Centered Design & Engineering (HCDE) | Dev + UX + PM hybrid volunteers |
| **MIS / Information Systems** | Management Information Systems, Information Systems, Business Analytics, IT Management, BIT | PM/BA/data volunteers the CS channel misses |
| **Design** | Graphic Design, Visual Communication, Digital Media, Interaction Design, UX Design, Communication Design, Game Art | The design gap — GiveCamp needs designers for nonprofit projects |
| Data | Data Science, Applied Data, Business Intelligence, Statistics | Data volunteers |
| Professional programs | Continuing Ed / certificate programs (web dev, UX, data bootcamps) | Fast, career-focused volunteers |

Collect **two target types per department**:
1. **Department inbox** (`info@`, `advising@`, program coordinator) — safe, sendable.
2. **Program director / professor emails** from the public faculty directory — used for a *personalized, low-volume* second touch, not a blast.

## 4.4 Contact resolution

- Scrape department "contact" + "faculty" pages for `mailto:` links and plain-text emails.
- Fall back to validated standard patterns (`info@`, `advising@`) with MX check — never guess-send.
- Skip generic university-level addresses (already covered), skip career-center addresses (PRD #6 done).
- Mark `email_status` per row; unresolved rows go to manual review, not dropped.

## 4.5 Copy variants (three tones, same ask)

| Variant | Audience | Angle |
| ------- | -------- | ----- |
| `department-cs` | CS / software / data dept | Real-world portfolio projects; "bring a team of students" |
| `department-design` | Graphic / UX / visual design | **Nonprofit design briefs need designers**; portfolio + real clients |
| `department-mis` | MIS / info systems / business analytics | Product/PM/BA experience; planning + stakeholder work |
| `professor` | Named instructor of a project/capstone course | Short personal note: "your capstone students could apply their skills for a nonprofit in one weekend" |

Each carries a tracked link:
`https://givebutter.com/WlAKAi?utm_source=university&utm_medium=email&utm_campaign=volunteer2026&utm_content=<school-slug>-<dept-slug>`

# 5. Component Specifications

## 5.1 Scraper (`Colleges/` — new, mirrors `Consulting/`)

Reuse the proven `Consulting/` pattern: `web-parser/` (requests + BeautifulSoup) for friendly `.edu` pages, `browser.py` (real-Chrome CDP launcher) only if a school blocks plain requests.

- **Input:** `Colleges/data/schools.csv` (hand-seeded name + homepage + optional dept URLs).
- **Per school:** crawl 1–2 levels deep from the school's "Academics"/"Departments" page, matching department keywords (CS, informatics, information systems, design, UX, data…).
- **Extract:** `school`, `department`, `dept_url`, `contact_name`, `contact_title`, `email`, `source_url`.
- **Politeness:** ≥1 s delay, real UA, `robots.txt` respected, page cap per school, stop-on-block, log misses.
- **Output:** `Colleges/data/departments_raw.csv`.

## 5.2 Registry (`Colleges/data/registry.csv` → Google Sheet tab)

- Dedupe key: **lowercased email**. Secondary: `school + department`.
- Also load the **PRD #6 sent list** and mark those `already_contacted` so we never re-send.
- New sheet tab (recommend in the existing `College` sheet used by `.env.college`, or a fresh `College Outreach` tab).

**Columns:** `school, department, bucket(cs|informatics|mis|design|data), contact_name, contact_title, email, email_status, send_status, copy_variant, tracked_link, source_url, notes`

## 5.3 GMailer integration

- Reuse the existing `college` profile (`GMailer/.env.college`) + `email/college.html`, **or** create `GMailer/.env.college-dept` with department-specific templates (`college-cs.html`, `college-design.html`, `college-mis.html`, `professor.html`).
- Sheet must expose `Name` and `Email` columns (GMailer requirement); map `contact_name`/`department` → `Name`.
- Keep the ≥600 s floor. `--limit N` for review batches.
- **Human gate:** first batch (10 emails across all 3 variants) → Mike reviews tone → approve → send → then batches.
- Bounce cleanup + tracking tab reuse existing GMailer machinery.

# 6. Non-Functional Requirements

| Category | Requirement |
| -------- | ----------- |
| Politeness | ≥1 s delay, real UA, robots.txt, no auth-walled pages, stop-on-block |
| Data hygiene | Public directory data only; dedupe by email; never re-email PRD #6 contacts |
| Compliance | GMailer ≥600 s floor; one message per person |
| Idempotency | `email_status` / `send_status` make re-runs safe |
| Portability | Raw scrape kept; registry rebuildable |
| Privacy | Faculty emails used only for this one outreach; not stored beyond the campaign sheet |

# 7. Implementation Phases

| Phase | Deliverable | Exit criteria |
| ----- | ----------- | ------------- |
| 1. Seed school list | `schools.csv` | ≥30 schools incl. UW Bothell/Tacoma, Bellevue College, bootcamps |
| 2. Department scraper | `departments_raw.csv` | ≥80 dept targets; each with a URL |
| 3. Registry + dedupe | Sheet tab live | 0 duplicate emails; PRD #6 contacts flagged |
| 4. Email resolution | `email` populated | ≥80 resolved, MX-checked |
| 5. Copy variants | 3–4 HTML templates | Mike approves first batch |
| 6. Send + track | sends logged | ≥80 sent; attribution live |

# 8. Open Questions

- Do we send **department inboxes only**, or also individual **professors**? (Spec leans: inboxes first, professors as a personalized second wave.)
- Which sheet: reuse the existing `College` sheet, or a new `College Outreach` tab? (Reuse avoids a new service-account share.)
- Does the design copy need a **sample nonprofit project brief** attached to be credible to designers?
- Bootcamps: worth a separate phone/LinkedIn touch, or email only?
- Are student **clubs** already covered elsewhere (TODO.md mentions ~6 student groups) — avoid double-contacting those.

# 9. Risks

| Risk | Mitigation |
| ---- | ---------- |
| `.edu` sites block/rate-limit scraping | Politeness + real-Chrome fallback + stop-on-block; manual entry for blocked schools |
| Faculty inbox spam perception | Personalized `professor` variant, low volume, one send, clear opt-out line |
| Design/MIS students feel the ask isn't for them | Dedicated copy variants + design project examples |
| Double-emailing a person via multiple lists | Email-level dedupe + PRD #6 exclusion list |
| Low faculty reply rate | Also send to department inbox; give a named coordinator a specific next step |
| Send volume vs. Gmail limits | GMailer 600 s floor; spread batches across days |

---

> **Completion rule:** when this PRD is complete (implemented and verified), move this file into `docs/prds/completed/`.

_- End of Document -_
