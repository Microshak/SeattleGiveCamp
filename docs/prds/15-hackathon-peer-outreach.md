**SEATTLE GIVECAMP**

**Hackathon & Conference Peer Outreach (Cross-Promotion)**

_Product Requirements Document_

Version 0.1 — Draft

Author: Mike (Volunteer & Fundraising Lead)

| **Status** | **Version** | **Last Updated** | **Classification** |
| ---------- | ----------- | ---------------- | ------------------ |
| Draft      | 0.1         | 2026-09-11       | Internal           |

> Parent PRD: `docs/prds/0-volunteer-channel-campaign.md`. **Distinct from `completed/10-hackathon-platforms.md`**: PRD #10 *listed GiveCamp on directories* (Unstop/Devpost/MLH). This PRD reaches the **organizers of peer events and tech conferences** and asks them to cross-promote GiveCamp to *their* participants.

# 1. Executive Summary

People who already attend hackathons are — by definition — the exact people who would volunteer at GiveCamp. Instead of only advertising to them through directories, we can ask the **organizers of other hackathons and tech conferences** to share our ask with their mailing list, Discord/Slack, or at their closing ceremony.

This is a **peer-to-peer, relationship-based** channel: one warm message to a hackathon organizer (e.g. **DubHacks**, UW's collegiate hackathon) can reach hundreds of active, motivated builders. The same play works for Seattle tech conferences (CascadiaJS, THAT Conference, PyCascades, DevOpsDays) where attendees are already in a giving frame of mind.

**Important:** this is *not* paid sponsorship and *not* competing-event poaching. The framing is mutual: their participants get a way to keep building for good after their event ends, and we promote their event too.

# 2. Background & Problem Statement

## 2.1 Current Situation

- PRD #10 got GiveCamp **listed** on Unstop + Devpost. That reaches people *browsing* for hackathons, but doesn't leverage the *organizer audiences* of established events.
- DubHacks (UW), the largest collegiate hackathon in the PNW, and similar events have **thousands of participants**, active Discords, and organizers who often welcome cross-promotion of community events.
- Tech conferences have **session lineups, sponsor Slack channels, and newsletters** — all shareable surfaces.
- No one has asked peer organizers directly. This is a warm, high-signal, low-volume channel — a natural companion to PRD #14 (professional orgs) and PRD #1 (meetups).

## 2.2 Constraints

- **Relationship-based, not bulk.** Target named organizers (director, sponsorship/community lead) — not `info@`.
- **Respect event rules.** Some hackathons prohibit promotion of other events in their Discord; ask the organizer, don't post unprompted.
- **No poaching framing.** Never imply their participants should skip their event; frame as "after your event, keep the momentum."
- **Timing matters.** Best reach is right before/after a peer event (participants are engaged) or during conference talk-submission/attendee cycles.
- **Respect rate limits** on Discord/Slack/LinkedIn — same posture as PRD #1/#3.

# 3. Goals & Success Metrics

## 3.1 Goals

- Registry of **≥25 peer hackathons + tech conferences** with a Puget Sound / PNW tie and a named organizer contact.
- Get **≥8 organizers to share** GiveCamp with their participants (mailing list / Discord / Slack / closing note).
- Recruit **hackathon alumni** who want to keep building for nonprofits.
- Cross-promote partner events back to our audience (reciprocity).

## 3.2 Success Metrics

| Metric | Target | Notes |
| ------ | ------ | ----- |
| Peer events in registry | ≥25 | Hackathons + conferences |
| Named organizer contacts | ≥20 | Director / community lead |
| Organs/spaces where we get shared | ≥8 | List, Discord, Slack, newsletter, closing |
| Signups attributed | ≥8 | `utm_source=hackathon` / `conference` |
| Reciprocal promos offered | ≥5 | Goodwill + repeatable relationship |

# 4. Approach

## 4.1 Pipeline Overview

```
Discovery                    Registry                 Delivery
─────────                    ────────                 ────────
Collegiate hackathons ──┐      ┌──────────────┐       ┌── Email to organizer
Civic/nonprofit hacks ──┼────► │ Google Sheet │ ────► ├── Discord/Slack DM
Tech conferences      ──┤      │ "Peer Events"│       └── Post in approved
Startup weekends      ──┘      │ deduped vs   │            community space
                               │ PRD #10      │
                               └──────┬───────┘              ▼
                                      │                signup (utm)
                             organizer contact resolution
```

## 4.2 Target events (seed list)

| Type | Events (PNW focus) |
| ---- | ------------------ |
| **Collegiate hackathons** | **DubHacks (UW)**, DubHacks Next, UW HCDE/Info design jams, WWU hackathon, WSU hackathons, Seattle U hackathon, Hack the Ridge? (verify) |
| Civic / social-good hacks | National Day of Civic Hacking (Seattle), **Open Seattle** civic hack nights, Random Hacks of Kindness, DemocracyLab hackathons, Code for America events |
| High-school / youth | CodeDay Seattle, Technovation (WA teams), Girls Who Code hackathons |
| Tech conferences | **CascadiaJS**, **THAT Conference (PNW)**, **PyCascades**, **DevOpsDays Seattle**, Seattle Code Camp, Write the Docs (Portland), Seattle Design Festival / AIGA Design Week |
| Startup / innovation | Techstars Startup Weekend Seattle, Seattle Startup Week, AngelHack Seattle |
| AI / data | AI Tinkerers Seattle, Seattle AI Society hackathons, ML/data community hacks |

**Note:** ops meetup-style groups route to PRD #1; orgs with formal membership route to PRD #14.

## 4.3 The ask (mutual, not poaching)

> "Love what [Event] does for the community. Seattle GiveCamp is a one-weekend, nonprofit-focused hackathon a few weeks later — a natural next step for participants who want to keep building for good. Could you share our signup with your participants? Happy to promote [Event] to our volunteers too."

Tracked link:
`https://givebutter.com/WlAKAi?utm_source=hackathon&utm_medium=<email|discord|post>&utm_campaign=volunteer2026&utm_content=<event-slug>`

## 4.4 Contact resolution

1. Event site → "Team"/"Organizers"/"Contact" page → named director/community lead email.
2. Public Discord/Slack join → DM a listed organizer (human, respectful, no channel spam).
3. LinkedIn organizer profile (manual, ≤1 short session/day).
4. Conference: program/community chair or sponsor-contact address.

# 5. Component Specifications

## 5.1 Registry (Google Sheet tab `Peer Events`)

| Col | Field |
| --- | ----- |
| A | `event` |
| B | `type` (collegiate, civic, youth, conference, startup, ai) |
| C | `event_url` |
| D | `event_date` |
| E | `contact_name` |
| F | `contact_title` |
| G | `email` |
| H | `share_channel` (email / discord / slack / newsletter / closing) |
| I | `copy_variant` |
| J | `tracked_link` |
| K | `email_status` |
| L | `send_status` |
| M | `shared` (did they agree to share) |
| N | `notes` |

## 5.2 GMailer integration

- New profile `GMailer/.env.hackathon`: `GOOGLE_SHEET_NAME=Peer Events`, `OUTREACH_TRACKING_TAB=Peer Events Tracking`, `EMAIL_HTML_FILE=hackathon.html`, `FILTER=FALSE`, 600 s floor.
- Template `GMailer/email/hackathon.html` — short, peer-to-peer, reciprocity offer, one CTA.
- **Human gate:** first batch (5–10) → Mike review → approve → send.

## 5.3 Non-email shares (runbook)

A `PEER_EVENTS.md` runbook (like `POSTING.md`): for each event, the space (Discord channel/Slack), its rules, the blurb to paste, and the requirement that a **human posts** (never automated channel spam).

# 6. Non-Functional Requirements

| Category | Requirement |
| -------- | ----------- |
| Relationship-first | Named organizer only; no bulk channel spam |
| Rules | Respect each community's self-promo rules; ask before posting |
| Reciprocity | Offer to promote partner events to our audience |
| No double-touch | Dedupe vs. PRD #10 directories and PRD #1 meetups |
| Compliance | GMailer ≥600 s floor; Discord/Slack/LinkedIn human-posted + rate-limited |
| Idempotency | `email_status` / `send_status` prevent repeat asks |

# 7. Implementation Phases

| Phase | Deliverable | Exit criteria |
| ----- | ----------- | ------------- |
| 1. Seed registry | `Peer Events` tab | ≥25 events with URLs |
| 2. Contact resolution | organizer names/emails | ≥20 resolved |
| 3. Copy + profile | `.env.hackathon` + `hackathon.html` | Mike approves first batch |
| 4. Organizer outreach | sends logged | 100% of resolved contacted |
| 5. Track shares + signups | `shared` column | ≥8 share commitments; attribution live |

# 8. Open Questions

- Do we have **existing relationships** with any hackathon organizers we should use first? (Warm intros beat cold email.)
- Should we offer **reciprocal promo** (post their event in our channels) for every partner, or only active ones?
- Conference sponsorships are paid — is *unpaid* community-list sharing realistic for CascadiaJS/THAT, or only for smaller events?
- Is there a **hackathon-alumni** group (past DubHacks participants) we can target directly?
- Do we coordinate with PRD #10's Unstop/Devpost presence to avoid looking like double-listing?

# 9. Risks

| Risk | Mitigation |
| ---- | ---------- |
| Organizers see it as competing-event poaching | Mutual framing; never ask participants to skip; offer reciprocity |
| Discord/Slack mods delete/ban for promo | Ask organizer first; human-only posts; follow each community's rules |
| Cold organizer emails ignored | Warm-intro-first list; short peer-to-peer copy; timing near their event |
| Overlap with PRD #10/#1 channels | Registry dedupe + shared `utm_source` taxonomy |
| Timing misses the participant cycle | Track `event_date`; schedule send around it |

---

> **Completion rule:** when this PRD is complete (implemented and verified), move this file into `docs/prds/completed/`.

_- End of Document -_
