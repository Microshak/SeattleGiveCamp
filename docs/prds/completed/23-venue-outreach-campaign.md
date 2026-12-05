**SEATTLE GIVECAMP**

**Venue Outreach Campaign (Call-First + Email Fallback)**

_Product Requirements Document_

Version 0.1 — Draft

Author: Mike (Volunteer & Fundraising Lead)

| **Status** | **Version** | **Last Updated** | **Classification** |
| ---------- | ----------- | ---------------- | ------------------ |
| Draft      | 0.1         | 2026-09-12       | Internal           |

> **Parents:** `brainstorm-venues.md` (options) and `22-venue-contact-discovery.md` (the contact data). This PRD covers **how we actually ask** the venues — the phone campaign and the email fallback.

> **✅ CLOSED 2026-09-25** — a team member secured a replacement venue before this campaign launched; it was never run. §6 (copy sweep) still applies: "Microsoft Building 122" needs updating across the outreach copy once the new venue is public.

# 1. Executive Summary

Microsoft Building 122 is gone. We need a venue for **~100 people, Oct 16–18, 2026 (Fri evening → Sun afternoon)**, and facility decisions are made **on the phone**, not in a cold inbox. PRD #22 has already filled the `Venue Sources` sheet with websites; the `Venues` tab now holds phone numbers and emails.

This PRD defines the **outreach loop**:

1. **Call** the highest-probability venues first, from a prioritized call list, with a short script.
2. **Email** the rows that only have an email (no phone) — via GMailer, using `venue.html`.
3. **Record** every outcome in the `Venues` tab (`call_status`, `call_outcome`, `call_date`, `send_status`) so nothing is called twice and follow-ups are obvious.

The goal is a **confirmed venue with a signed/emailed commitment within two weeks**.

# 2. Background & Problem Statement

## 2.1 Current Situation

- Host venue lost (Microsoft Building 122, Redmond).
- `Venues` sheet: ~80 candidate venues across nonprofits, colleges, corporate, coworking, libraries, halls, hotels.
- `resolve-urls` + `scrape` (PRD #22) populate phone/email/contact per venue.
- Marketing copy across the repo still says "Microsoft Building 122" — a venue change triggers a **copy sweep** (see §6).

## 2.2 Constraints

- **Short timeline.** Every week without a venue blocks logistics (food, A/V, insurance, signage).
- **One operator.** The call list must be prioritized so Mike's calling time goes to the venues most likely to say yes.
- **Nonprofit budget.** We prefer **donated or nonprofit-rate** space; we can offer **sponsor recognition** ("Venue Sponsor").
- **Facilities gatekeepers.** First contact is usually a receptionist or events coordinator, not the decision-maker. The script must route us to the right person.
- **No spam.** One call + one follow-up email per venue, then stop unless they engage.

# 3. Goals & Success Metrics

| Metric | Target | Notes |
| ------ | ------ | ----- |
| Priority-1 venues contacted | 100% | Top of the call list |
| Venues reached by phone | ≥50% of calls | Tracked in `call_status` |
| Site visits / tours booked | ≥3 | Strong buying signal |
| **Venue confirmed** | **1** (by 2026-09-26) | The campaign's whole purpose |
| Email-only rows contacted | 100% | GMailer `venue` profile |
| Reply rate (email) | ≥10% | Warmer than typical cold B2B |
| Copy sweep done after confirmation | 100% | No stale "Microsoft" references |

# 4. Approach

## 4.1 The call loop (primary)

**Order:** `priority` 1 → 2 → 3, and within a priority, the categories most likely to say yes:
nonprofits/community → colleges → libraries/municipal → coworking → corporate (in-kind) → halls → hotels.

**Per venue:**
1. Open the `Venues` tab row; read `phone_raw`, `phone_label`, `contact_name`, `department`, `notes`.
2. Dial. Ask for the **events/facilities/rentals** person (see script).
3. Log immediately: `call_status`, `call_outcome`, `call_date`.
4. If interested → send the **venue requirements one-pager** the same day (email), set a follow-up date.
5. If voicemail → leave the short voicemail, then send the follow-up email; retry once in 2 business days.
6. If no answer → `no_answer`, retry once.

**Call windows:** Tue–Thu, 9:30–11:30am and 1:30–3:30pm local. Avoid Monday mornings and Friday afternoons.

## 4.2 The email fallback (GMailer)

- New profile `GMailer/.env.venue`: `GOOGLE_SHEET_NAME=Venues`, `OUTREACH_TRACKING_TAB=Venue Tracking`, `EMAIL_HTML_FILE=venue.html`, `FILTER=FALSE`, 600 s floor.
- GMailer already **skips rows with a blank `Email`**, so the same `Venues` tab works for both calling and emailing.
- Template `GMailer/email/venue.html` — short, one ask, with:
  - who we are (501(c)(3), 15 years, 100+ volunteers, 8 nonprofit projects),
  - exactly what we need (space, dates, ~100 people, tables/power/WiFi),
  - what we bring (our own catering, insurance/COI, sponsor recognition, a free community event),
  - one CTA ("Could you host us, or point me to the right person?").
- **Variants** (same skeleton, different framing): `nonprofit` (mission partnership), `college` (free community event + student volunteering), `corporate` (in-kind sponsorship + employee engagement), `venue` (standard commercial).
- Tracked link: `https://givebutter.com/WlAKAi?utm_source=venue&utm_medium=email&utm_campaign=volunteer2026&utm_content=<venue-slug>` (for email rows where we also want signup attribution).

## 4.3 What we're asking for (the requirements one-pager)

| Need | Detail |
| ---- | ------ |
| Capacity | ~100 people seated at tables (8 project teams) |
| Dates/times | Fri Oct 16 evening (kickoff) → Sun Oct 18 afternoon (demos). Setup access earlier Fri. |
| Layout | Long tables + chairs; power for ~100 laptops; floor boxes/power strips welcome |
| **WiFi** | Guest WiFi for ~120 devices — the #1 blocker. Confirm before anything else. |
| A/V | Projector/big screen + mic for kickoff and Sunday demos |
| Food | Space for catered meals (we bring our own) or a kitchenette nearby |
| Parking | Free or cheap parking for ~100 |
| Access | ADA accessible; evening access Fri/Sat |
| Cost | Donated or nonprofit rate preferred; sponsor-funded otherwise |
| Paperwork | We can provide 501(c)(3) proof + certificate of insurance (COI) |

# 5. Component Specifications

## 5.1 Prioritized call list (generated from the sheet)

`Venues/data/call_list.csv` (and a readable `Venues/call_list.md`) generated from `venues.csv`:
- rows with a phone, sorted by `priority` then category rank,
- columns: `priority, Name, category, city, phone_raw, phone_label, department, contact_name, email, call_status, best_angle`.

**Angle per category** ("best_angle"): the one-line hook to lead with (e.g. nonprofit → "mission partnership + we cover costs"; college → "free community event + student volunteering").

## 5.2 Call script (`Venues/call_script.md`)

A short script with: opener, the ask, the 4 most likely objections + responses, voicemail, and the follow-up email. Kept to one page so it's usable live.

## 5.3 GMailer profile + template

`GMailer/.env.venue` + `GMailer/email/venue.html` as specified in §4.2. First send is a **10-row review batch** (`--limit 10`) that Mike approves before the rest.

## 5.4 Recording outcomes

| Column | Values |
| ------ | ------ |
| `call_status` | new → queued → called → voicemail → no_answer → callback → interested → scheduled → declined → dead |
| `call_outcome` | Free text: who you spoke to, what they said, next step |
| `call_date` | Date of last call |
| `send_status` | blank → sent (for the email half) |

`push` (PRD #22) **preserves these columns**, so re-running the pipeline never wipes your call notes.

## 5.5 Sponsor tie-in

A confirmed venue is a **sponsor conversation**: "Venue Sponsor" recognition (logo on materials, mentions) offsets the cost (PRD #9).

# 6. The copy sweep (blocking follow-up)

Once a venue is confirmed, **every "Microsoft Building 122" reference must change**. Known locations:
- `volunteer_campaign/outreach/*` (Discord, Reddit, Meetup, LinkedIn, Idealist, VolunteerMatch, GeekWire drafts)
- `Fundraising/outreach/*`, `Fundraising/kb/*`, `Fundraising/OverScew.md`
- `FormFillerouter/givecamp_profile.yaml`, `FormFillerouter/mikeTODO.md`
- `docs/prds/completed/10-hackathon-platforms.md` (listing text)
- Live listings: Unstop, Devpost, Idealist, VolunteerMatch, GiveButter campaign page

**Rule:** don't sweep until the venue is confirmed, then do it in **one pass** with a documented search (`grep -ri "Building 122" --include="*.md" --include="*.yaml"`).

# 7. Non-Functional Requirements

| Category | Requirement |
| -------- | ----------- |
| Calling etiquette | One call per venue per day; no repeat calls after a clear "no" |
| Logging | Every attempt logged before the next call |
| Email discipline | GMailer ≥600 s floor; one email per venue; approved first batch |
| Accuracy | Never state a date/venue detail we don't have; no invented insurance or budget claims |
| Privacy | Business contacts only; no personal numbers |
| Idempotency | `call_status`/`send_status` prevent duplicate contact |

# 8. Implementation Phases

| Phase | Deliverable | Exit criteria |
| ----- | ----------- | ------------- |
| 1. Call list | `call_list.csv` / `call_list.md` | Every phone row ranked, with angle |
| 2. Call script | `call_script.md` | One-page script + objections + voicemail |
| 3. Email half | `.env.venue` + `venue.html` | 10-row review batch approved |
| 4. Call wave 1 | priority 1 called | 100% attempted, outcomes logged |
| 5. Call wave 2 | priority 2–3 | Follow-ups + tours booked |
| 6. Confirm | venue committed | Written confirmation on file |
| 7. Copy sweep | all references updated | `grep "Building 122"` returns nothing live |

# 9. Open Questions

- **Is Oct 16–18 locked?** Date flexibility multiplies the options enormously.
- **What is the venue budget?** Determines whether hotels are viable.
- **Do we have a COI / liability insurance?** Schools and many venues require it — have it ready.
- **Can we offer a "Venue Sponsor" package?** Needs sponsor-deck sign-off.
- **Is there a Microsoft contact** who could point us at an alternative building or partner space?

# 10. Risks

| Risk | Mitigation |
| ---- | ---------- |
| Gatekeepers won't transfer | Ask specifically for "events / facilities / room rentals"; use the venue's booking URL if one exists |
| WiFi can't handle 100 devices | Make it the first question; get it in writing |
| No nonprofit rate | Offer "Venue Sponsor" recognition; use a sponsor to fund |
| Wrong/defunct numbers | `phone_alt` column; log `call_status=dead` so the list stays clean |
| Slow decision cycle | Ask for a site visit early — tours accelerate approvals |
| Date locked but no venue | Fall back to one-day / capped-headcount plan (`brainstorm-venues.md` §11) |
| Stale "Microsoft" copy after a win | The §6 sweep is a required phase, not a nice-to-have |

---

> **Completion rule:** when this PRD is complete (implemented and verified), move this file into `docs/prds/completed/`.

_- End of Document -_
