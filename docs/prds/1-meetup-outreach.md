**SEATTLE GIVECAMP**

**Meetup Organizer Outreach**

_Product Requirements Document_

Version 0.1 — Draft

Author: Mike (Volunteer & Fundraising Lead)

| **Status** | **Version** | **Last Updated** | **Classification** |
| ---------- | ----------- | ---------------- | ------------------ |
| Draft      | 0.1         | 2026-09         | Internal           |

> Parent PRD: `docs/prds/0-volunteer-channel-campaign.md`. This document scopes the **Meetup** channels of that campaign into an implementable feature.

# 1. Executive Summary

Meetup is where Seattle developers actually gather in person, and organizers are the gatekeepers of those audiences. This document specifies how the campaign reaches the six high-value Seattle Meetup groups identified in the channel registry (New Tech Seattle, Seattle JS, Seattle Python, GDG Seattle, Seattle DevOps, and the AWS/Azure user groups) by contacting each **organizer directly** with a personalized ask and a tracked signup link.

The delivery mechanism is the same "real browser + persistent session" approach validated in PRD #0: the operator performs a **one-time manual login seed** (Meetup uses social login — Google/Apple/Facebook, plus email/password with hCaptcha), the session is persisted, and subsequent organizer outreach is rate-limited to at most one batch per 12 hours. Copy is drafted by the local LLM and reviewed by the operator before any message is sent.

# 2. Background & Problem Statement

## 2.1 Current Situation

The `TODO.md` strategy explicitly calls out Meetup: *"target organizers directly, don't just post a listing."* Posting a generic listing to a Meetup group rarely converts; a direct message to the organizer — who can share the link in an announcement or offer a table/lightning-talk slot — is the high-leverage action.

Today that outreach is entirely manual: find the organizer, write a DM, send it, remember who replied. Across six groups this is slow and inconsistent, and there is no per-group attribution.

## 2.2 Constraints

- **Meetup login is social-first.** The operator's account is Facebook-linked. We will **never script the Facebook login** (account-lockout risk); instead the operator logs in once inside a persistent browser profile and the saved session is reused.
- **Rate limit.** At most one automation attempt per 12 hours (`AUTOPOST_RATE_LIMIT_HOURS`). Repeated failures draw attention and are avoided.
- **No public API for messaging.** Meetup offers no supported API for contacting organizers; the work is browser automation via `chrome-devtools-mcp` driving real Chrome.
- **Single operator + one-week timeline.** The feature must be usable within days, not weeks.

# 3. Goals & Success Metrics

## 3.1 Goals

- Contact the organizer of each of the six target groups with a personalized, tracked ask.
- Ask for one of three outcomes: share the signup link to members, a table at an event, or a lightning-talk slot.
- Attribute any resulting signups to the specific group via the tracked link.

## 3.2 Success Metrics

| Metric | Target | Notes |
| ------ | ------ | ----- |
| Organizers contacted | 6/6 | From the channel registry (`platform=meetup`) |
| Organizer response rate | ≥30% | Meetup organizer DMs typically outperform cold email |
| Signups attributable to a Meetup group | ≥1 tracked signup | Via `utm_source=meetup` + `utm_content` |
| Time per organizer message | <5 min | After session is seeded |

# 4. Approach

## 4.1 Delivery Model

```
Operator (one-time)          Toolkit (repeatable)
──────────────────          ─────────────────────
Log in to Meetup once ─────► persistent Chrome profile (cookies saved)
        │                             │
        │                             ▼
        │               chrome-devtools-mcp drives real Chrome
        │                             │
        │                             ▼
        │               discover organizer → draft DM (LLM)
        │                             │
        ◄──────── human review ────────┘
        │                             │
        │                             ▼
        │               send DM (≤1 batch / 12 h) → mark sheet
```

## 4.2 The Three Asks (chosen per group)

1. **Share the link** — lowest friction; organizer posts our tracked signup link in an announcement.
2. **Table** — a physical presence at an upcoming event.
3. **Lightning-talk slot** — a 2–5 minute pitch to the group.

The LLM drafts the message with the ask appropriate to the group's size/format; the operator picks the final ask before send.

# 5. Component Specifications

## 5.1 Session Bootstrap (one-time)

- Launch real Chrome via `chrome-devtools-mcp` with `--userDataDir` set to a dedicated Meetup profile (e.g. `~/.cache/chrome-devtools-mcp-cli/meetup`).
- Open `https://www.meetup.com/login/`; the operator completes the login challenge manually (Facebook/Google/Apple, or email+password + hCaptcha).
- Confirm the "Keep me logged in" box is checked so the session persists.
- **Acceptance test:** restart the browser and confirm the session is still logged in without re-entering credentials.

## 5.2 Organizer Discovery

- For each target group, resolve the group URL and identify its organizer(s) and the contact affordance (group "Contact" / "Message organizer" button, or a linked external contact).
- Record the organizer name + contact path in the registry's `notes`/`target_url` columns.
- **Flag:** if a group has messaging disabled (or requires joining first and that isn't viable), it is **dropped and replaced** with another Seattle tech group so the target count stays at six. A backup bench of candidate groups is maintained from meetup.com search.

## 5.3 Message Drafting (LLM)

- Reuse `givecamp_profile.yaml` facts + the group's name/format to draft a short DM.
- Injects the group's **tracked link** from the registry (e.g. `...utm_source=meetup&utm_content=new_tech_seattle`).
- Strict "no invented facts" rule (same guard as the emailer draft mode).
- Output written to the registry `copy` column; status → `drafted`.

## 5.4 Send + Rate Limiting

- Human reviews the first message; sends proceed only after explicit approval.
- At most one send batch per 12 hours (`AUTOPOST_RATE_LIMIT_HOURS`); the tool records the last-send timestamp and refuses to send again before the window elapses.
- On **logged-out detection** (or any CAPTCHA/checkpoint), the tool stops immediately and surfaces the "re-seed session" prompt rather than retrying.

## 5.5 Tracking

- Each group uses its registry `tracked_link`; no new link generation needed.
- On response/outcome, the operator updates the registry `status` and `notes`.

# 6. Non-Functional Requirements

| Category | Requirement | Detail |
| -------- | ----------- | ------ |
| Safety | Never script the Facebook login; no retry loops | Rate limit + logged-out stop |
| Cost | Zero recurring cloud LLM cost | Local `llm-server` |
| Persistence | Session survives restarts | Dedicated `--userDataDir` profile |
| Idempotency | Re-running never re-sends to the same organizer | Registry status gate + last-send timestamp |
| Observability | Every send logged with group + timestamp | Registry + console |

# 7. Technology Dependencies

| Component | Technology | Purpose |
| --------- | ---------- | ------- |
| Browser | `chrome-devtools-mcp` CLI (real Chrome) | Drive Meetup UI with persistent session |
| Runtime dir | `XDG_RUNTIME_DIR=/tmp/mcp-runtime` | Workaround for read-only `/run/user/1000` in sandbox |
| Copy | Local `llm-server` (Qwen 3.5) | Draft organizer DMs |
| Facts | `givecamp_profile.yaml` | Prompt injection source of truth |
| Registry | Google Sheets (`Volunteer Channels` tab) | Target list + tracked links + status |

# 8. Implementation Phases

## Phase A — Session bootstrap (0.5 day)
- Stand up the persistent Meetup profile; operator does the one-time login seed.
- Verify session persistence across a browser restart.

## Phase B — Discovery + drafting (0.5–1 day)
- Resolve organizers + contact paths for the six groups; update registry.
- Draft the six messages; statuses → `drafted`.

## Phase C — Pilot send (0.5 day)
- Operator approves one message; send to one organizer as a pilot.
- Verify delivery + tracking link correctness.

## Phase D — Full send + tracking (ongoing)
- Send the remaining groups respecting the 12 h rate limit.
- Track responses and signups; update registry.

# 9. Open Questions & Decisions Needed

**Decisions made:**

- **Meetup account:** the operator's Facebook-linked account. The operator completes the Facebook login once, manually, inside the persistent profile; the login is never scripted.
- **Messaging disabled:** a group that disables messaging (or can't be reached) is **dropped and replaced** with another Seattle tech group, keeping the target count at six.
- **Primary ask:** **share the signup link only.** No table or lightning-talk asks for now.

**Phase A verified (2026-09):**

- Session bootstrap succeeded — logged in as **Mike Roshak** via Facebook after several login/verification steps (Facebook presented extra checks, so treat the account as having 2FA-style verification; it only needs to be completed once).
- **"Keep me logged in" worked:** after a full browser restart, Chrome landed on `https://www.meetup.com/home/` with no "Log in"/"Sign up" buttons.
- Persistent profile: `volunteer_campaign/.profiles/meetup` (gitignored). It is driven via CDP on port `9222` (system `python3` has Playwright `connect_over_cdp`) or chrome-devtools-mcp `--userDataDir`.

**Remaining open:** none for Phase A/B; per-group organizer/messaging discovery details are Phase B.

# 10. Risks & Mitigations

| Risk | Severity | Mitigation |
| ---- | -------- | ---------- |
| Meetup/Facebook account restriction | High | Real browser + persistent session; never script login; ≤1 batch/12 h; stop on checkpoint |
| Session expires mid-campaign | Medium | Logged-out detection → operator re-seeds; no auto-retry |
| Organizer DMs disabled for some groups | Medium | Fall back to external contact or event-page comment |
| LLM draft off-tone | Low | Human review before every send |

---

> **Completion rule:** when this PRD is complete (implemented and verified), move this file into `docs/prds/completed/`.

_- End of Document -_

Seattle GiveCamp | seattlegivecamp.org
