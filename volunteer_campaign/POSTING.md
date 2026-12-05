# Volunteer Campaign — Posting Runbook

**Purpose:** one-stop checklist for posting each volunteer recruitment channel. Copy + tracked link live in the MongoDB **`channels`** collection (`copy` and `tracked_link`). After posting, set `status` → `posted` with `python -m sgc.cli channel set-status <channel_id> posted`. The `outreach/*.md` files are optional exports (`sgc.cli channel export-copy`), never the source of truth.

**Base signup link (tracked):** `https://givebutter.com/WlAKAi?utm_source=<channel>&utm_medium=<type>&utm_campaign=volunteer2026&utm_content=<sub>`

> ⚠️ **Reddit sitewide 10% rule:** keep self-promo well under ~10% of account activity. Never paste the same link into many subs in a burst.

---

## Reddit

- **Accounts:** your Reddit account.
- **Rules:** post only where a sub allows it. Verified guidance in the channel `notes`:
  - **r/hackathon** — ✅ top-level post (done, live).
  - **r/csMajors** — top-level, student angle (queued).
  - **r/SeattleWA** — top-level, community angle (queued).
  - **r/Seattle** — weekly self-promo thread (comment, not top-level).
  - **r/webdev** — "Showoff Saturday" thread (comment).
  - **r/programming, r/cscareerquestions** — skip.
- **Steps:** paste `copy` → `tracked_link` → `sgc.cli channel set-status <id> posted`.
- **Autopilot:** `python3 reddit_post.py` handles the top-level channels (rate-limited to `AUTOPOST_RATE_LIMIT_HOURS`).

## Discord

- **Access:** you must already be in the server and be able to post in a `#volunteer`/`#jobs` channel. A bot only works if a server admin invites it (`DISCORD_BOT_TOKEN`).
- **Steps:** paste the casual `copy` + link once per server → `sgc.cli channel set-status <id> posted`.

## Meetup

- **Access:** logged-in persistent Chrome profile (`~/.profiles/meetup`), one-time seed done.
- **Steps:** DM the organizer (copy + tracked link). Autopilot: `python3 send_next.py` — sends the next drafted channel, ≤1 per `AUTOPOST_RATE_LIMIT_HOURS`, detects logged-out, Telegram alert.

## LinkedIn

- **Access:** persistent Chrome profile (`~/.profiles/linkedin`), one-time login seed.
- **Steps:** post the professional `copy` (or ask past volunteers to reshare) + tracked link. Assisted-manual; rate-limited.

## University career centers

- **Access:** coordinator emails (`organizations[kind=college]`).
- **Steps:** send the `university` copy via GMailer or GiveButter; mark `posted`. (See `prds/6`.)

## Listing sites / hackathon directories

- **Idealist** (live), **VolunteerMatch** (verify), **UWKC** (live), **Benevity** (live) — confirm each points at a tracked link.
- **GeekWire** — submitted (✅).
- **Devpost** — live (`seattle-givecamp-2026.devpost.com`) ✅.
- **Unstop** — optional; "host a hackathon" flow is fiddly (Deferred).

## Referral / sponsor / testimonials

- **Ambassador referral** — give each ambassador their own tracked link (`utm_content=ambassador_<name>`); ask 5–10 past volunteers to recruit 2–3 each.
- **Sponsor cross-promo** — once sponsors locked, share a one-line blurb + link internally.
- **Testimonials** — LinkedIn/Instagram posts from past volunteers, each with a tracked link.

---

## How to mark a channel posted

```
python -m sgc.cli channel set-status <channel_id> posted
```

`set-status` writes `posted_at` and the status atomically in MongoDB. `python -m sgc.cli channel list` shows the queue.

**Posting is the human step** except where the autopilots (`send_next.py`, `reddit_post.py`) or form submits are explicitly automated.
