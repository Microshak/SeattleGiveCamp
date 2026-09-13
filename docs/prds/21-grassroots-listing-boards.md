**SEATTLE GIVECAMP**

**Grassroots Listing Boards**

_Product Requirements Document_

Version 0.1 — Draft

Author: Mike (Volunteer & Fundraising Lead)

| **Status** | **Version** | **Last Updated** | **Classification** |
| ---------- | ----------- | ---------------- | ------------------ |
| Draft      | 0.1         | 2026-09-12       | Internal           |

> Parent PRD: `docs/prds/0-volunteer-channel-campaign.md`. Extends PRD #5 (Idealist / VolunteerMatch / Benevity / GeekWire / UWKC) with lower-cost, higher-reach **grassroots** boards that were never tried.

# 1. Executive Summary

PRD #5 covered the "official" nonprofit listing sites. This PRD adds the **grassroots** boards where real people actually browse: **Craigslist "volunteers"**, **Eventbrite**, **Handshake** (college students), **Volunteer.gov**, neighborhood **Nextdoor**/community calendars, and local library/community-center bulletin boards.

Individually each is small. Together they are cheap, fast, geographically precise, and — importantly — **each is a `utm_content` we can compare** when deciding what to repeat.

**First, verify what's already live** so we don't duplicate PRD #5.

# 2. Background & Problem Statement

## 2.1 Current Situation

Already done (per PRD #5): **Idealist ✅, VolunteerMatch ✅, UWKC ✅**; **GeekWire ⛔ blocked by reCAPTCHA**; **Benevity** needs login for the featured ask.

Never attempted: Craigslist, Eventbrite, Handshake, Volunteer.gov, Nextdoor, neighborhood blogs/calendars, physical bulletin boards.

## 2.2 Constraints

- **Some are form-based and may need human entry** (no bot-friendly API).
- **Craigslist ToS.** Post in the correct category (`volunteers`) and city; no bulk posting, no duplicates. One post, renewed manually.
- **Eventbrite** is designed for ticketed events; a free "event" with registration is the right shape (link the GiveButter signup, don't double-track registrations).
- **Handshake** requires a verified employer/nonprofit account and is aimed at students — coordinate with PRD #12/#17 so we're not duplicating campus outreach.
- **Volunteer.gov** is US federal; nonprofit listings may require eligibility checks and take time.

# 3. Goals & Success Metrics

| Metric | Target | Notes |
| ------ | ------ | ----- |
| Boards verified as already-live | 100% of PRD #5 items | Avoid duplicate work |
| New listings published | ≥6 | Craigslist, Eventbrite, Handshake, Volunteer.gov, Nextdoor, 1 community calendar |
| Physical boards | ≥3 | Library/community-center/coffee-shop flyers |
| Referral signups | ≥15 | `utm_source=<board>` per board |
| Cost | $0 | No paid placement |

# 4. Approach

## 4.1 Pipeline

```
Verify existing ──► Register/create ──► Publish listing ──► Track
(PRD #5)            accounts            (form or post)      utm_source=<board>
                                                    │
                                            human entry where
                                            automation is disallowed
                                                    │
                                    Physical boards (flyer + QR)
```

## 4.2 Board-by-board plan

| Board | How | Effort | Notes |
| ----- | --- | ------ | ----- |
| **Craigslist → volunteers** | Post under `volunteers` in Seattle/Eastside | Low | Free; renew manually. No duplicate posts. |
| **Eventbrite** | Create a free event, description + signup link | Low | Gives us a public event page; useful for Nextdoor/newsletter shares |
| **Handshake** | Verify nonprofit account, post opportunity | Medium | Coordinate with PRD #12/#17 (colleges) |
| **Volunteer.gov** | Create listing (eligibility may apply) | Medium | Federal portal; long lead time — start early |
| **Nextdoor** | Post in local neighborhoods (via a member) | Low | Very local; good for physical/logistics volunteers |
| **Community calendars** | Submit to neighborhood blog/calendar | Low | Capitol Hill, Ballard, etc. (also PRD #20) |
| **Physical boards** | Flyer with QR code → tracked link | Low | Libraries, community centers, coffee shops |
| **Library/community-center boards** | Ask front desk; some require approval | Low | Coordinate with PRD #14/#22 venue conversations |

## 4.3 QR codes for physical boards

Generate a QR per location pointing at
`https://givebutter.com/WlAKAi?utm_source=grassroots&utm_medium=flyer&utm_campaign=volunteer2026&utm_content=<location-slug>`
so we can tell which boards actually produce signups.

# 5. Component Specifications

## 5.1 Registry — `Volunteer Channels` sheet (PRD #0), `platform=grassroots`

- `channel_id` = `grassroots-<board-slug>`
- `platform` = add `grassroots` to the PRD #0 enum (or reuse the closest existing value)
- `target_url` = the listing URL once live
- `notes` = account used, renewal date, approval needed
- `status` = `new` → `linked` → `drafted` → `posted` / `rejected` / `skipped`

## 5.2 Flyer asset

One A5/A4 flyer: what GiveCamp is, the date, "all skill levels", the QR, and the signup URL in plain text. Store in `outreach/assets/` (or `Fundraising/Assets/` if that's where design assets live) and reuse for PRD #12 campus boards.

## 5.3 Verification step (do this first)

| Item | Source of truth | Result to record |
| ---- | --------------- | ---------------- |
| Idealist | PRD #5 | ✅ live |
| VolunteerMatch | PRD #5 | ✅ live |
| UWKC | PRD #5 | ✅ live |
| GeekWire calendar | PRD #5 | ⛔ reCAPTCHA — manual submit |
| Benevity featured | PRD #5 | needs login |
| Unstop / Devpost | PRD #10 | ✅ live |

Record any that have **expired** since PRD #5 (listings lapse) and re-post them in Phase 2.

# 6. Non-Functional Requirements

| Category | Requirement |
| -------- | ----------- |
| ToS | One post per board; no bulk/duplicate posting; follow each site's rules |
| Human-in-the-loop | Form-based boards are human-submitted (form-filler only where allowed, per PRD #0 Phase 4) |
| Tracking | Every board gets its own `utm_content`; QR for physical |
| Accuracy | Same facts everywhere (date/venue must match the final venue) |
| Idempotency | Registry status prevents duplicate posts |

# 7. Implementation Phases

| Phase | Deliverable | Exit criteria |
| ----- | ----------- | ------------- |
| 1. Verify existing | Verification table | PRD #5 items confirmed/expired |
| 2. Accounts | Craigslist, Eventbrite, Handshake, Volunteer.gov | Accounts ready |
| 3. Publish | ≥6 listings live | URLs recorded in registry |
| 4. Physical | Flyer + ≥3 boards placed | QR links live |
| 5. Track | `utm_source` per board | ≥15 signups |

# 8. Open Questions

- **Who owns the accounts?** Craigslist and Eventbrite postings should be tied to a durable org identity, not a personal one.
- Is GiveCamp **eligible for Volunteer.gov** (federal portal) and is the lead time acceptable?
- Do we have a **flyer design** already, or do we reuse the sponsorship deck's visual language?
- Should Eventbrite registrations flow into GiveButter, or stay separate (double-counting risk)?
- Which neighborhood blogs are worth it (PRD #20 already covers some)?

# 9. Risks

| Risk | Mitigation |
| ---- | ---------- |
| Duplicate work with PRD #5 | Phase 1 verification is a hard gate |
| Craigslist post removed as spam | One clear post in the right category; no repeats |
| Eventbrite splitting registration data | Send people to GiveButter; Eventbrite stays informational |
| Handshake approval delays | Start early; it's a long-lead item |
| Physical flyers with a stale venue | Only print after the venue is confirmed (see PRD #23 §6 copy sweep) |
| Low quality leads from broad boards | Track per-board signups and drop the losers next year |

---

> **Completion rule:** when this PRD is complete (implemented and verified), move this file into `docs/prds/completed/`.

_- End of Document -_
