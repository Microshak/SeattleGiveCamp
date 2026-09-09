**SEATTLE GIVECAMP**

**Volunteer Signup Channel Campaign & Attribution Toolkit**

_Product Requirements Document_

Version 0.1 — Draft

Author: Mike (Volunteer & Fundraising Lead)

| **Status** | **Version** | **Last Updated** | **Classification** |
| ---------- | ----------- | ---------------- | ------------------ |
| Complete   | 1.0         | 2026-09         | Internal           |

# 1. Executive Summary

Seattle GiveCamp is short on volunteers for the 2026 event and must maximize signups within roughly one week. The existing one-way email layer (alumni, student groups, college groups) is live, but every additional channel in the recruitment plan is currently untracked: there is no way to tell which posting actually drove a signup, and no ready-made copy tuned for each community.

This document specifies a lightweight **Volunteer Signup Channel Campaign & Attribution Toolkit**. It maintains a registry of every recruitment channel (Reddit subs, Discords, Meetup groups, LinkedIn groups, listing sites, university career centers, and referral/sponsor cross-promotion), generates a unique tracked signup link per channel, drafts channel-appropriate copy with the local LLM, and records posting status in a Google Sheet.

**Design philosophy:** deterministic code handles the plumbing (channel registry + tracked links + status), the existing local LLM handles only copy drafting, and a human (the event owner) performs the actual posting wherever automation is against a platform's terms. This keeps the system safe, fast to ship, and immediately useful.

# 2. Background & Problem Statement

## 2.1 Current Situation

The recruitment strategy in `TODO.md` lists ~30 discrete channels across Reddit, Discord, Meetup, LinkedIn, listing sites, and universities. Today:

- The only live layer is one-way email, whose results are not attributable to any particular message.
- Every future channel would post the same bare `https://givebutter.com/WlAKAi` link, so none of the channels can be compared.
- Copy must be hand-written per channel, which is slow and inconsistent.

## 2.2 Constraints

- **One week to impact signups.** Anything built must produce usable output within days, not weeks.
- **Single operator.** Mike is the only person doing outreach; the toolkit must reduce his per-channel effort, not add administrative burden.
- **No paid cloud LLM cost.** Copy drafting runs against the local `llm-server` (Qwen 3.5 via llama.cpp).
- **Platform rules vary.** Automated posting is fine for some listing forms but violates Reddit/Discord norms and many ToS. The toolkit separates *drafting + tracking* (safe to automate) from *posting* (human, except approved form-based channels).
- **Existing assets.** `givecamp_profile.yaml` is the single source of truth for org facts; the Google service account already has Sheets access.

# 3. Goals & Success Metrics

## 3.1 Goals

- Give every channel a unique, tracked signup link before that channel is posted to.
- Produce channel-appropriate draft copy in one batch, in minutes, using the local LLM.
- Centralize channel status so Mike can see at a glance what is pending, drafted, posted, or rejected.
- Make next year's "which channels are worth repeating" decision data-driven.

## 3.2 Success Metrics

| Metric | Target | Notes |
| ------ | ------ | ----- |
| Channels with a tracked link before posting | 100% | Enforced by the link generator |
| Copy drafts generated per channel | 100% of registry rows | Human review before post |
| Time to generate full channel set + copy | < 1 day | After registry is populated |
| Signup attribution per channel | Measured | GiveButter `WLAKAI` captures UTM natively |
| New volunteer signups (target) | **251** | Set 2026-09 |

# 4. System Architecture

## 4.1 Overview

Four small pieces, each independently shippable:

1. **Channel Registry** — a new Google Sheet tab that is the source of truth for what to post, where, and its status.
2. **Link Generator** — a deterministic Python function that builds a UTM-tagged GiveButter URL from a channel's slug + medium. No LLM, no network beyond writing to the sheet.
3. **Copy Generator** — a Python CLI that reads the registry, drafts copy per channel using the local LLM, and writes it back (file + sheet status).
4. **Posting Runbook** — a human checklist per platform (which subs/threads, mod rules, who to DM). The toolkit tracks status; Mike performs the posts.

## 4.2 Data Flow

```
Channel Registry (Google Sheet)
        │  read rows (status = new)
        ▼
Link Generator ──► writes tracked link per row (status = linked)
        │
        ▼
Copy Generator (LLM) ──► drafts copy per row (status = drafted)
        │
        ▼
Mike reviews + posts manually ──► marks row posted / rejected + notes
        │
        ▼
Attribution (later): GiveButter UTM/source analytics, or short-link clicks
```

## 4.3 Tracking Link Scheme

Base URL (to confirm in Phase 0): `https://givebutter.com/WlAKAi`

UTM parameters appended per channel:

| Param | Meaning | Example |
| ----- | ------- | ------- |
| `utm_source` | Channel slug | `reddit`, `discord-uwcse`, `meetup-newtech`, `linkedin`, `geekwire`, `volunteermatch`, `idealist`, `benevity`, `uw-career` |
| `utm_medium` | Delivery type | `post`, `dm`, `email`, `listing`, `referral` |
| `utm_campaign` | Fixed campaign id | `volunteer2026` |
| `utm_content` | Specific sub/group/thread | `r_seattle`, `uw_cse_discord`, `new_tech_seattle` |

Example:
`https://givebutter.com/WlAKAi?utm_source=reddit&utm_medium=post&utm_campaign=volunteer2026&utm_content=r_seattle`

`utm_term` is intentionally omitted (paid-search only).

# 5. Component Specifications

## 5.1 Channel Registry (Google Sheet)

New tab named **`Volunteer Channels`** in the existing recruitment spreadsheet (same sheet the emailer writes to; final location TBD in Open Questions).

Columns:

| Col | Field | Type | Description |
| --- | ----- | ---- | ----------- |
| A | `channel_id` | text | Stable slug, e.g. `reddit-r-seattle` |
| B | `channel_name` | text | Human name, e.g. `r/Seattle` |
| C | `platform` | enum | `reddit` `discord` `meetup` `linkedin` `geekwire` `volunteermatch` `idealist` `benevity` `university` `referral` `sponsor` `hackathon` |
| D | `target_url` | text | Where the post goes (sub URL, DM target, listing URL) |
| E | `tracked_link` | text | Generated UTM URL (written by Link Generator) |
| F | `copy` | text | Draft copy (written by Copy Generator) |
| G | `status` | enum | `new` → `linked` → `drafted` → `posted` / `rejected` / `skipped` |
| H | `posted_at` | timestamp | Set when Mike marks posted |
| I | `notes` | text | Mod-approval needed, post removed, etc. |
| J | `clicks` / `signups` | number | Attribution, filled later if available |

Initial registry is seeded from `TODO.md` (see Appendix A).

## 5.2 Link Generator

Deterministic, no dependencies beyond `gspread` + `python-dotenv` (already used by `GMailer`).

- Input: a row's `channel_id`, `platform`, optional `utm_content`.
- Maps `platform` → default `utm_medium` (e.g. `meetup` → `dm`, `volunteermatch` → `listing`, `referral` → `referral`).
- Builds the URL with `urllib.parse.urlencode` (correct encoding, no manual string munging).
- Idempotent: if a row already has a `tracked_link`, it is not overwritten.
- Writes `tracked_link` and advances `status` from `new` → `linked`.

## 5.3 Copy Generator

Python CLI, reuses `llm-server` + `givecamp_profile.yaml` (the same facts the FormFillerouter injects).

- Reads all rows with `status = linked`.
- Selects a **per-channel prompt template** by `platform` (Reddit post ≠ meetup-organizer DM ≠ listing description ≠ career-center email ≠ LinkedIn post).
- Injects `build_profile_text()` (org facts, mission, event date/location, signup link) plus the tracked link.
- Calls the local LLM once per channel, temperature ~0.4, with an explicit "no invented facts" rule (same guard as the emailer draft mode).
- Writes output to a per-channel markdown/text file under `outreach/` and to the sheet's `copy` column; advances `status` → `drafted`.
- **Human-in-the-loop by design:** nothing is posted automatically from this step.

Prompt templates required (initial set):

| Platform | Tone / ask |
| -------- | ---------- |
| `reddit` | Community-first, no marketing speak; check each sub's self-promo rules; often a comment in a weekly thread |
| `discord` | Casual, short, one clear link; respect channel rules |
| `meetup` | Direct pitch to the *organizer* (DM/email), ask for a table or lightning-talk slot or a share |
| `linkedin` | Professional; short post for reshare by past volunteers |
| `volunteermatch` / `idealist` / `geekwire` / `benevity` | Listing-style description fields (may reuse `Fundraising/kb` copy) |
| `university` | Email to CS career-center coordinator; student-friendly, resume/portfolio angle |
| `referral` | Ask past volunteers to each recruit 2–3 people |
| `sponsor` | Internal-share ask to sponsors/ERGs |

## 5.4 Posting Runbook (human)

A `POSTING.md` companion doc with, per platform: the exact accounts/logins, rule checkboxes (self-promo, weekly-thread rules), and a "paste copy + tracked link → mark posted" reminder. The toolkit never posts on the human's behalf except for explicitly approved form-based listing channels in Phase 4.

## 5.5 (Stretch) Listing Auto-Submit — Phase 4

The existing `FormFillerouter` engine (Playwright + LLM form filling) is repurposed for the *form-based* listing channels where automation is allowed:

- GeekWire event calendar (free submission).
- VolunteerMatch / Idealist listing updates.
- Benevity "get featured/promoted" contact form.

This is deliberately deferred: it needs per-site selectors/prompts and per-site approval, and is not required for the one-week signup push.

## 5.6 Credentials & Platform Automation Posture

Credentials live in `volunteer_campaign/.env` (gitignored), with a documented `volunteer_campaign/.env.example` as the committed template. A credential in `.env` only enables automation on platforms that support it:

| Platform | Automation posture | Credential |
| -------- | ------------------ | ---------- |
| Reddit | Official OAuth "script" app via PRAW (draft + rule-check + post where permitted) | `REDDIT_CLIENT_ID` / `REDDIT_CLIENT_SECRET` / `REDDIT_USERNAME` / `REDDIT_PASSWORD` |
| Discord | Bot API, but the bot must be invited by each server admin first | `DISCORD_BOT_TOKEN` (token alone is insufficient) |
| Meetup | Auto-post via real browser + persistent session (rate-limited) | `MEETUP_USERNAME` / `MEETUP_PASSWORD` + `MEETUP_PROFILE_DIR` |
| LinkedIn | Auto-post via real browser + persistent session (rate-limited) | `LINKEDIN_USERNAME` / `LINKEDIN_PASSWORD` + `LINKEDIN_PROFILE_DIR` |
| GiveButter | Manual dashboard read for v1; optional API for auto-attribution later | `GIVEBUTTER_API_KEY` (deferred) |

**Auto-post mitigations (Meetup + LinkedIn).** Neither platform offers a public API for what we need, so the tool drives a real browser. To reduce detection and account risk, the following are mandatory in code:

1. **Rate limit** — at most one automation attempt per `AUTOPOST_RATE_LIMIT_HOURS` (default 12 h). Repeated failures are a detection signal and are avoided by design.
2. **Persistent session** — Playwright `launch_persistent_context(user_data_dir=*_PROFILE_DIR)` stores cookies/localStorage between runs, so the account is never logged in fresh each time (fresh logins are the main "hacky" signal). Profile dirs are gitignored.
3. **Real-browser fingerprint** — launch a real Chrome/Chromium via the Chrome DevTools Protocol (the same mechanism as the `chrome-devtools-mcp` project) rather than Playwright's automation-stamped browser, and/or apply `playwright-stealth` to mask `navigator.webdriver` and related flags.
4. **2FA caveat** — if an account has two-factor auth, the first run is done once manually in the persistent profile to satisfy the login challenge; the saved session then avoids re-login.

Detection is *reduced*, never eliminated: LinkedIn/Meetup also weigh IP reputation, session age, and behavior. The rate-limit + persistent-session + real-browser combination is the accepted residual-risk posture.

**Verified environment (for implementation).** `chrome-devtools-mcp` CLI v1.7.0 is installed at `~/.npm-global/bin/chrome-devtools` and drives the system Chrome 151 (a real browser, not Playwright's automation-stamped Chromium). Two operational notes, already confirmed working:

- The daemon writes its pid file under `$XDG_RUNTIME_DIR`; in this sandbox `/run/user/1000` is read-only, so set `XDG_RUNTIME_DIR=/tmp/mcp-runtime` (or any writable dir) before invoking it.
- Per-platform persistent sessions are specified with `--userDataDir` (e.g. `~/.cache/chrome-devtools-mcp-cli/meetup`, `.../linkedin`); cookies/localStorage persist there across runs, satisfying the "keep me logged in / don't re-login" requirement. `chrome-devtools list_pages` was verified to return a live page.

# 6. Non-Functional Requirements

| Category | Requirement | Detail |
| -------- | ----------- | ------ |
| Cost | Zero recurring cloud LLM cost | All drafting uses local `llm-server` |
| Safety | Rate-limited, persistent-session automation only for approved platforms | Meetup/LinkedIn: ≤1 attempt/12 h; Reddit via API; all other platforms human-posted |
| Idempotency | Re-running a step never duplicates links or copy | Status field gates each step |
| Durability | Registry lives in Google Sheets | Same durability as existing email tracking |
| Maintainability | Add a channel = add a sheet row | No code change required for new channels |
| Observability | Every run logs channel + action | Console + sheet status column |

# 7. Technology Dependencies

| Component | Technology | License / Cost | Purpose |
| --------- | ---------- | -------------- | ------- |
| Registry | Google Sheets + `gspread` | Free | Channel list + status |
| Links | Python stdlib (`urllib`) | — | UTM URL construction |
| Copy | Local `llm-server` (Qwen 3.5, llama.cpp) | Free / local | Drafting |
| Facts | `givecamp_profile.yaml` | Existing asset | Prompt injection source of truth |
| Sheets auth | `GMailer/seattlegivecamp-1373-0bf9a18afc34.json` | Existing asset | Service-account access |

# 8. Implementation Phases

## Phase 0 — Verify foundations (0.5 day)
- Confirm canonical signup URL and that GiveButter captures/keeps UTM params (test link + one dummy submission path).
- Confirm service account has Editor access to the recruitment spreadsheet; create `Volunteer Channels` tab.
- Set the signup target number.

## Phase 1 — Registry + Link Generator (0.5–1 day)
- Seed registry from `TODO.md` (Appendix A).
- Implement `link_generator.py`; run it; every channel gets a tracked link.

## Phase 2 — Copy Generator (1–2 days)
- Implement `copy_generator.py` + per-platform prompt templates.
- Generate the full batch; Mike reviews/adjusts; statuses → `drafted`.

## Phase 3 — Post & track (ongoing, immediate)
- Mike posts manually per `POSTING.md`; marks `posted` with timestamp + notes.
- Track early signals (which links are actually being clicked, if GiveButter exposes them).

**Tracking (done 2026-09):** the volunteer GiveButter campaign is **`WLAKAI`** (account 97715 campaign `508665`, Active). GiveButter captures `utm_source`/`utm_content` natively (per docs "Native UTM tracking by channel"). Read attribution from the GiveButter dashboard → Campaign → **Reports/Custom Reports** (or the campaign's transactions), then record per-channel counts in the sheet's `clicks_signups` column. No API key needed for the manual read; a `GIVEBUTTER_API_KEY` could automate it later.

> **Open:** the volunteer **signup target number** (success metric) still needs Mike to set it.

## Phase 4 — Stretch: listing auto-submit (post one-week push)
- Adapt `FormFillerouter` for GeekWire / VolunteerMatch / Idealist / Benevity forms.
- Ambassador + sponsor cross-promo trackers.

# 9. Open Questions & Decisions Needed

| Question | Options | Needed by |
| -------- | ------- | --------- |
| Canonical signup URL | `https://givebutter.com/WlAKAi` vs `https://seattlegivecamp.org/event-register/` vs both | Phase 0 |
| Does GiveButter surface UTM source/referrer analytics? | Verify; if not, fall back to short links for click counts | Phase 0 |
| Which spreadsheet hosts the new tab? | Reuse emailer sheet vs FormFillerouter sheet vs new dedicated sheet | Phase 0 |
| Signup target number for the week | **251 (decided)** | Phase 0 |
| Does Mike want a short-link account later (cleaner links in posts)? | Deferred; UTM-only for now | Phase 3 |

# 10. Risks & Mitigations

| Risk | Severity | Mitigation |
| ---- | -------- | ---------- |
| GiveButter drops UTM params, attribution breaks | High | Verify with a test link in Phase 0 before mass posting; fallback to short links |
| LLM copy is off-tone or violates a sub's rules | Medium | Human review before posting; per-sub rule checklist in `POSTING.md`; conservative prompts |
| Reddit/Discord self-promo removal | Medium | Post where allowed (weekly threads, mod-approved); never mass-post |
| LinkedIn/Meetup account restriction from automated posting | High | Rate limit (≤1 attempt/12 h) + persistent session + real-browser fingerprint; pause automation on first checkpoint/CAPTCHA |
| Registry scope creep delays the one-week push | Medium | Ship Phases 1–2 first; defer Phase 4 form auto-submit |
| Mike spends time on admin instead of posting | Low | Idempotent, one-command link + copy generation |

# Appendix A — Initial Channel Registry Seed (from TODO.md)

| channel_id | platform | channel_name | target / note |
| ---------- | -------- | ------------ | ------------- |
| `reddit-r-seattle` | reddit | r/Seattle | check self-promo rules |
| `reddit-r-seattlewa` | reddit | r/SeattleWA | check self-promo rules |
| `reddit-r-programming` | reddit | r/programming | likely weekly thread only |
| `reddit-r-webdev` | reddit | r/webdev | likely weekly thread only |
| `reddit-r-csmajors` | reddit | r/csMajors | student angle |
| `reddit-r-cscareerquestions` | reddit | r/cscareerquestions | resume/experience angle |
| `reddit-r-hackathons` | reddit | r/hackathons | high-fit audience |
| `discord-uw-cse` | discord | UW CSE Discord | #volunteer/#jobs channel |
| `discord-uw-acm` | discord | UW ACM Discord | |
| `discord-uwb-acm` | discord | UW Bothell ACM | |
| `discord-seattle-tech` | discord | Seattle tech Discords | |
| `meetup-newtech` | meetup | New Tech Seattle | DM organizer directly |
| `meetup-seattlejs` | meetup | Seattle JS | DM organizer |
| `meetup-seattlepython` | meetup | Seattle Python | DM organizer |
| `meetup-gdgseattle` | meetup | GDG Seattle | DM organizer |
| `meetup-seattledevops` | meetup | Seattle DevOps | DM organizer |
| `meetup-aws-azure-ug` | meetup | AWS/Azure user groups | DM organizer |
| `idealist` | idealist | Idealist.org | confirm 2026 listing is live |
| `volunteermatch` | volunteer | VolunteerMatch.org | listing already exists |
| `benevity` | benevity | Benevity | request featured/promoted |
| `geekwire` | geekwire | GeekWire event calendar | free submission |
| `linkedin-pnw-groups` | linkedin | PNW dev groups + reshare | ask past volunteers to reshare |
| `university-career-centers` | university | CS department career centers | email coordinators |
| `referral-ambassadors` | referral | Ambassador/team-captain | ask 5–10 alumni to recruit 2–3 each |
| `sponsor-cross-promo` | sponsor | Sponsor internal share | once sponsors locked |
| `hackathon-unstop` | hackathon | Unstop hackathon directory | create our own listing |
| `hackathon-devpost` | hackathon | Devpost hackathon directory | create our own listing |

---

> **Completion rule:** when this PRD is complete (implemented and verified), move this file into `docs/prds/completed/`.

_- End of Document -_

Seattle GiveCamp | seattlegivecamp.org
