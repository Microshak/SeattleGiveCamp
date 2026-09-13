**SEATTLE GIVECAMP**

**Press, Podcasts & Content Marketing**

_Product Requirements Document_

Version 0.1 — Draft

Author: Mike (Volunteer & Fundraising Lead)

| **Status** | **Version** | **Last Updated** | **Classification** |
| ---------- | ----------- | ---------------- | ------------------ |
| Draft      | 0.1         | 2026-09-12       | Internal           |

> Parent PRD: `docs/prds/0-volunteer-channel-campaign.md`. Complements PRD #5 (listing sites incl. GeekWire) and PRD #4 (LinkedIn) — this is **earned media and owned content**, not listings or social posting.

# 1. Executive Summary

Every other channel asks people directly. **Press, podcasts, and content let people find us** — and they carry third-party credibility that a cold post can't. A single GeekWire mention or a local tech-podcast segment reaches thousands of Seattle tech workers in a context where volunteering sounds natural rather than spammy.

This PRD covers:

1. **Earned media** — a short press release + pitches to local tech/nonprofit press and newsletters.
2. **Podcasts** — a 20–30s "value add" pitch to Seattle tech/nonprofit podcasts, offering a guest or a mention.
3. **Owned content** — one genuinely useful article (an impact story), used as the thing we *link to* from every other channel.

# 2. Background & Problem Statement

## 2.1 Current Situation

- GeekWire event-calendar submission is handled by PRD #5. **Editorial coverage is not.**
- No press release exists; no media list; no evergreen "what is GiveCamp / why it matters" article.
- Every outreach channel currently links to a bare signup form. An **impact story** gives the ask credibility and something for others to share.

## 2.2 Constraints

- **One operator, no PR agency.** Everything must be templated and low-effort.
- **Timing.** Local press needs lead time and a hook; a "volunteers needed for an event in 4 weeks" story is weak. Hooks: *15th year*, *$500K+ in pro bono work*, *8 nonprofits served*, *tech equity gap*.
- **No paid placement.** Earned/organic only (any paid promotion belongs to PRD #9 sponsorship).
- **Accuracy.** Every number in a press release must trace to `givecamp_profile.yaml` or the campaign data. Never invent statistics.

# 3. Goals & Success Metrics

| Metric | Target | Notes |
| ------ | ------ | ----- |
| Media/newsletter targets identified | ≥20 | Seattle tech + nonprofit press |
| Pitches sent | ≥12 | Short, personalized |
| Placements / mentions | ≥2 | Article, newsletter blurb, or podcast |
| Podcast conversations started | ≥3 | Guest slot or a mention |
| Referral signups | ≥10 | `utm_source=press` / `utm_medium=podcast` |
| Owned article published | 1 | Evergreen, linkable |

# 4. Approach

## 4.1 Pipeline

```
Media list ──► Press release ──► Pitch ──► Placement ──► Track
   │              (1-page)        (short)    (article/     utm_source=press
   │                                          newsletter)
   └──► Podcast pitches ─────────────────────► Segment
   └──► Owned article (impact story) ────────► link target for all channels
```

## 4.2 Target media (seed list)

| Type | Targets |
| ---- | ------- |
| **Seattle tech press** | GeekWire (editorial, not just the calendar), Seattle Tech News/PNW newsletters, Built In Seattle, Puget Sound Business Journal (community/CSR desk) |
| **Nonprofit / community press** | Chronicle of Philanthropy (national, long shot), Washington Nonprofits, Seattle Foundation blog, UWKC community blog |
| **Podcasts** | Seattle tech podcasts (CascadiaJS/DevOps communities), nonprofit-tech podcasts, local "tech for good" shows — use PRD #15 conference contacts as warm intros |
| **Newsletters** | Seattle tech weekly newsletters, design/PM community newsletters (PRD #14 orgs often run one) |
| **Local/neighborhood** | Capitol Hill Blog, Ballard Blog, neighborhood calendars (also PRD #21) |

## 4.3 The pitch (short, hook-first)

**Subject:** `Seattle GiveCamp needs 100 tech volunteers for a weekend building software for local nonprofits`

> Hi [Name] — Seattle GiveCamp is a volunteer-run 501(c)(3). For 15 years we've brought local developers, designers, and PMs together for one weekend to build software for Seattle-area nonprofits — $500K+ in pro bono work and 150+ nonprofits served. Our 2026 event is Oct 16–18 and we're recruiting ~100 volunteers. Is that something you'd cover, or would a short guest segment work better?

**Rules:** ≤150 words, one ask, link to the owned article (not the signup form) so the coverage is informational, not fundraising.

## 4.4 Owned article (the link target)

One ~600–800 word piece, published on the GiveCamp site/blog:

> **"How [Nonprofit] got [thing] — and what a weekend of volunteer code can do"**

- Structure: the nonprofit's problem → what the GiveCamp team built → the measurable outcome → how a reader can join.
- Used as the destination for press pitches, LinkedIn posts, Reddit where a link is allowed, and sponsor/partner asks.
- Must be **finished before pitching** — press won't cover a "coming soon."

# 5. Component Specifications

## 5.1 Media registry (Google Sheet tab `Press & Media`)

| Col | Field |
| --- | ----- |
| A | `outlet` |
| B | `type` (press / newsletter / podcast / blog) |
| C | `contact_name` |
| D | `email` |
| E | `pitch_angle` |
| F | `status` (new → pitched → replied → placed → declined) |
| G | `pitched_at` |
| H | `placement_url` |
| I | `utm_content` |
| J | `notes` |

## 5.2 Assets

| Asset | Where |
| ----- | ----- |
| Press release (1 page) | `outreach/press-release.md` |
| Pitch templates (press / podcast) | `outreach/press-pitch.md` |
| Owned article | site/blog (draft in `outreach/impact-story.md`) |
| Media list | `Press & Media` sheet |

## 5.3 Tracking

- Press/article links: `utm_source=press&utm_medium=article|newsletter`
- Podcasts: `utm_source=press&utm_medium=podcast&utm_content=<show>`
- Record placements in the `Press & Media` tab so next year starts from a warm list.

# 6. Non-Functional Requirements

| Category | Requirement |
| -------- | ----------- |
| Accuracy | Every stat traces to `givecamp_profile.yaml`; no invented figures |
| Brevity | Pitches ≤150 words; press release = 1 page |
| Respect | One follow-up per outlet, then stop |
| Consistency | Same facts/messaging across all outlets |
| Tracking | Every placement gets a UTM link |

# 7. Implementation Phases

| Phase | Deliverable | Exit criteria |
| ----- | ----------- | ------------- |
| 1. Media list | `Press & Media` tab | ≥20 targets with contacts |
| 2. Owned article | Published impact story | Live URL exists |
| 3. Press release | 1-page release | Reviewed + accurate |
| 4. Pitch wave | Pitches sent | ≥12 sent |
| 5. Podcasts | Guest/mention requests | ≥3 conversations |
| 6. Track | Placements logged | ≥2 placements, ≥10 referral signups |

# 8. Open Questions

- Which past nonprofit partner would make the **strongest impact story**, and can we get their permission to tell it?
- Do we have **any personal media contacts** (board members, past volunteers) for warm intros?
- Is there an existing blog/CMS on `seattlegivecamp.org`, or does content need to live elsewhere?
- Any embargo/date sensitivities with the event date or the venue change?

# 9. Risks

| Risk | Mitigation |
| ---- | ---------- |
| No news hook ("volunteers needed" is weak) | Lead with the 15-year / $500K+ / nonprofit-impact angle instead |
| Few/no placements | Volume of pitches + warm intros; podcasts are easier than press |
| Statistic error in a release | Single source of truth (`givecamp_profile.yaml`); Mike reviews |
| Article never ships | Make it a Phase-2 blocker before pitching |
| Press coverage arrives too late | Pitch early; coverage is a long-tail channel, not a same-week fix |

---

> **Completion rule:** when this PRD is complete (implemented and verified), move this file into `docs/prds/completed/`.

_- End of Document -_
