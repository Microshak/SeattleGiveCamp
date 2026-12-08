# PRD 48 · Communities — Reddit, Meetup, Discord and the rest

| Status | Version | Depends on | Size |
|---|---|---|---|
| Ready | 1.0 | PRD 40. Reuses PRD 47's browser helper if present. (read `00-BRIEF.md` first) | ~1.5 days |

**Goal.** One grid of community tiles — subreddits, Meetup groups, Discord servers, Slack communities — where
each tile knows the room's rules and either prepares the post in a real browser or hands you the steps.

---

## 2 · Context you need

- 17 community channels exist in the mockup, drawn from the real 2026 run: 7 subreddits, 6 Meetup groups,
  4 Discord servers, plus LinkedIn groups and Slack communities.
- Real outcomes from 2026 that the UI must be able to represent: **r/hackathon and r/SeattleWA posted**;
  **r/csMajors and r/webdev rejected** (self-promo rules); **6 Meetup organizers emailed**, 2 sent, 3 drafted,
  1 skipped because messaging was disabled on the group; **Discord** requires joining first and reading the
  rules channel before posting.
- `channels` rows hold `platform`, `status`, `url`, `copy` (markdown), and `notes` (the room's rules, as
  written down by whoever read them).
- Many of these are **manual by nature**: no APIs, no automation. The tile must be honest — "open the thread,
  post this text, come back and mark it done" — rather than pretending.
- Mockup: `redesign/volunteer-communities.html` (17 tiles in one grid, status chips, `Draft & post` /
  `View thread` actions).

## 3 · In scope

- `GET /volunteers/communities` — the grid, with a segmented filter by platform (All / Reddit / Meetup /
  Discord / Other) and the header counts from the mockup.
- A tile action matrix, chosen by `platform`:
  - **reddit** — open the subreddit in CDP Chrome, navigate to submit, paste title + body from the channel's
    copy, stop before submit. If the sub has a weekly thread (r/Seattle), open the thread and paste the comment
    instead.
  - **meetup** — if the group allows messaging: open the message composer, paste, stop. If
    `notes` says messaging disabled: tile action is `Email organizer` and opens a `mailto:`/GMailer draft, and
    the chip reads `skipped · messaging disabled`.
  - **discord** — tile shows the steps (join, read rules, post in #jobs), with a copy button for the message.
    No automation.
  - **slack / linkedin** — steps + copy, same as discord.
- `POST /channels/{id}/copy` — regenerate the copy for this room from `facts.yaml` and the room's rules
  (respecting length limits: 300 chars for some Discords, title rules for subreddits).
- `POST /channels/{id}/mark` — human confirmation with a status: `posted` (with URL), `rejected` (with the
  reason), `skipped` (with the reason). Rejection is a first-class outcome — the 2026 run had two, and they are
  data, not failures.
- `GET /volunteers/communities/{id}` — a small detail pane with the room's rules, its history (what was tried,
  when, outcome) and the copy.
- `tests/test_communities.py` — action matrix per platform, copy length rules, status transitions.

## 4 · Out of scope

Auto-joining servers, auto-accepting rules, any bot posting, Reddit/Discord OAuth. No scraping of a room's
content. No scheduling.

## 5 · Data

`channels` (status, copy, notes, posted_url, outcome_reason), `runs` (one per action).

## 6 · Build

1. `sgc/communities.py` — `action_for(channel)` returning one of `post_reddit`, `dm_meetup`, `manual_steps`,
   and `why_manual(channel)`.
2. `sgc/copywriter.py` — `compose(channel, facts)` with per-platform constraints; falls back to a plain
   template when no AI is configured.
3. `app/routes/communities.py`.
4. `app/templates/channels/communities.html`, `partials/community_tile.html`,
   `partials/community_detail.html`.
5. Tests.

## 7 · Acceptance criteria

1. The grid renders 17 tiles, filterable by platform, with counts that match the filtered view.
2. A subreddit tile offers `Draft & post`; clicking it opens the composer in CDP Chrome with title and body
   pasted and **does not submit**.
3. A Meetup group whose `notes` say messaging is disabled shows `skipped · messaging disabled` and its action
   is `Email organizer` — no automation is attempted.
4. A Discord tile shows numbered manual steps and a copy button; it never claims to post.
5. Marking `rejected` requires a reason and stores it; the tile then shows the reason, not just a red chip.
6. Copy generation respects the per-platform limit and warns before truncating.
7. Every action writes one `runs` row with the channel id and the action name.
8. `pytest -q` passes without a browser; browser paths are behind the fake driver.

## 8 · Verification

```bash
python3 -m pytest tests/test_communities.py -q
curl -s http://127.0.0.1:8100/volunteers/communities | grep -c 'class="ltile'    # 17
curl -s 'http://127.0.0.1:8100/volunteers/communities?platform=reddit' | grep -c 'class="ltile'
python3 -c "from sgc.communities import action_for; print(action_for({'platform':'discord'}))"   # manual_steps
```

## 9 · Done means

Seventeen rooms, each with a tile that either prepares the post for you or tells you honestly that this one is
yours to do by hand — and every outcome, including the rejections, is recorded.
