**SEATTLE GIVECAMP**

**Slack Community Outreach**

_Product Requirements Document_

Version 0.1 — Draft

Author: Mike (Volunteer & Fundraising Lead)

| **Status** | **Version** | **Last Updated** | **Classification** |
| ---------- | ----------- | ---------------- | ------------------ |
| Draft      | 0.1         | 2026-09-12       | Internal           |

> Parent PRD: `docs/prds/0-volunteer-channel-campaign.md`. Sibling of PRD #3 (Discord) — same shape, different platform. Slack is where working professionals hang out during the day; Discord skews younger/student.

# 1. Executive Summary

Discord (PRD #3) reaches students and hobbyists. **Slack is where employed tech professionals actually are during the workday** — company Slacks, community Slacks, alumni Slacks, design/PM/data Slacks. Many have a `#jobs`, `#volunteer`, `#community`, or `#events` channel where a nonprofit ask is genuinely welcome.

This PRD builds a registry of Slack communities with a Puget Sound / tech-adjacent audience, identifies the right channel + posting rules for each, and posts through them (human-posted, one at a time, respecting each community's rules).

# 2. Background & Problem Statement

## 2.1 Current Situation

- No Slack channel exists in the campaign today; PRD #0's registry has no `slack` platform entry.
- Slack has no discovery API — you find communities through word of mouth, existing members, and "join our Slack" links on meetups/conferences/nonprofit sites.
- The advantage over Discord: **Members are senior.** Working devs, designers, PMs, and data folks — the people GiveCamp needs most, and the ones least likely to be on Reddit or Discord.

## 2.2 Constraints

- **You must be invited/joined first.** Most community Slacks are invite-only or have a join form.
- **No posting API without an app install.** A Slack app must be installed by a workspace admin — impractical at scale. **Posts are human** (same posture as Discord).
- **Rules vary and are enforced.** Many communities restrict self-promotion to a specific channel or a weekly thread.
- **Join links are ephemeral.** Slack invite links expire; the registry must record *how* to join, not just a URL.

# 3. Goals & Success Metrics

| Metric | Target | Notes |
| ------ | ------ | ----- |
| Slack communities in registry | ≥15 | Seattle/Puget Sound or PNW tech |
| Joined | ≥10 | Need an account/membership first |
| Posted (rules-permitting) | ≥8 | Human-posted |
| Signups attributed | ≥5 | `utm_source=slack` + `utm_content=<community>` |
| Follow-up contacts | ≥3 | Admin/community lead relationships |

# 4. Approach

## 4.1 Pipeline

```
Discovery                 Rules check            Post              Track
─────────                 ───────────            ────              ─────
"join our Slack" links ─┐  read #rules /    ─►  human post    ─►  utm_source=slack
existing members'       ├► #welcome /          in the right       + registry status
communities             │  pinned posts         channel/thread
alumni + company Slacks ┘
```

## 4.2 Where to find Slack communities

| Source | Examples / how |
| ------ | -------------- |
| **Meetup / conference sites** | Most groups and conferences (CascadiaJS, DevOpsDays) link a Slack — check their pages (ties to PRD #1, #15) |
| **Nonprofit-tech orgs** | Open Seattle, DemocracyLab, NTEN-adjacent groups |
| **Design / PM / data orgs** | AIGA/UXPA/PMI local chapters often run one (ties to PRD #14) |
| **University alumni / CS Slacks** | UW CSE alumni, bootcamp alumni Slacks (ties to PRD #12, #18) |
| **Diversity-in-tech communities** | Women Who Code, Blacks in Technology, Latinxs in Tech (ties to PRD #14) |
| **Ask directly** | Ask 2–3 well-connected past volunteers: "what Slacks are you in?" — this is the fastest path |
| **Company Slacks** | `#volunteer` / `#giveback` channels via a friendly employee (ties to PRD #9) |

## 4.3 Posting rules checklist (per community)

Before posting, record: **join method**, **the allowed channel** (`#jobs`, `#volunteer`, `#community`, `#random`), **whether self-promo needs mod approval**, and **any format constraints** (short, link-only, weekly thread).

**Default posture:** post in the most permissive appropriate channel, keep it to 3–5 lines, one link, no marketing language. If a community prohibits promo, **ask a mod first** or ask a member to share it instead.

# 5. Component Specifications

## 5.1 Registry — `Volunteer Channels` sheet, `platform=slack`

Reuses PRD #0's sheet (no new infrastructure). Columns already defined: `channel_id, channel_name, platform, target_url, tracked_link, copy, status, posted_at, notes, clicks_signups`.

Conventions:
- `channel_id` = `slack-<community-slug>`
- `target_url` = the join/invite URL (or "invite via <member>" when it's private)
- `notes` = the posting rules + which channel to use
- `status` = `new` → `linked` → `drafted` → `posted` / `rejected` / `skipped`

## 5.2 Copy (via PRD #0's copy generator)

Add a `slack` template to `copy_generator.py`'s platform map:

| Platform | Tone / ask |
| -------- | ---------- |
| `slack` | Casual-professional, 3–5 lines, no headers, one link, mention it's a free nonprofit weekend. Avoid anything that reads like recruiting spam — Slack users are sensitive to it. |

Tracked link: `https://givebutter.com/WlAKAi?utm_source=slack&utm_medium=post&utm_campaign=volunteer2026&utm_content=<community-slug>`

## 5.3 Runbook (`outreach/slack-POSTING-CHECKLIST.md`)

Mirrors the Discord checklist: per community — join link, channel, rules, whether mod approval is needed, and the exact blurb to paste. **Human posts only.**

# 6. Non-Functional Requirements

| Category | Requirement |
| -------- | ----------- |
| Rules | Never post where it's prohibited; ask a mod when unsure |
| Volume | One post per community; no DMs to members unless invited |
| Etiquette | No @channel/@here, no threads of follow-ups, no cross-posting the same blurb everywhere simultaneously |
| Tracking | Every post gets its own `utm_content` |
| Privacy | Don't publish member lists or export data |

# 7. Implementation Phases

| Phase | Deliverable | Exit criteria |
| ----- | ----------- | ------------- |
| 1. Discovery | Registry rows (`platform=slack`) | ≥15 communities with join method |
| 2. Rules capture | `notes` filled | Allowed channel + approvals known |
| 3. Join | Memberships | ≥10 joined |
| 4. Copy | Drafts + tracked links | Human-reviewed |
| 5. Post | Posts live | ≥8 posted where permitted |
| 6. Track | `utm_source=slack` | ≥5 signups |

# 8. Open Questions

- Which Slacks are **we already in** (Mike, past volunteers, board)? That's the fastest starting set.
- Do we have any **admin relationships** that allow a bot or a pinned post?
- Should we prioritise **company Slacks** (`#volunteer`) over community Slacks? (Company ones convert better but need an employee champion.)
- Is a 3–5 line blurb acceptable, or do some allow a longer "About" post?

# 9. Risks

| Risk | Mitigation |
| ---- | ---------- |
| Posting in the wrong channel → warning/removal | Rules checklist + ask a mod first |
| Reads like recruiting spam | Short, human, nonprofit framing; no attachments |
| Invite links expire | Record join *method*, re-verify before the run |
| Duplicate coverage with Discord/Meetup channels | Registry dedupe by community name |
| Low reach vs. effort | Focus on 5–8 large, active communities rather than the long tail |

---

> **Completion rule:** when this PRD is complete (implemented and verified), move this file into `docs/prds/completed/`.

_- End of Document -_
