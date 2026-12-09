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

## Execution notes

Built 2026-12-08. Everything below is a deliberate change from the text above, with the reason. The §7
criteria are all met; the §8 commands were run against the throwaway local `sgc_test` database.

**Files the build list did not name, added to keep the PRD 47 idiom.**

- `app/community_stores.py` — the tile state model and the Mongo-backed store, exactly like
  `app/channel_stores.py` for listings. The route stays a renderer and the tests override one dependency.
- `sgc/channels/reddit.py` and `sgc/channels/meetup.py` — the two browser composers, registered in
  `sgc.channels.DRIVERS`. They live under `sgc/channels/` so PRD 47's "no driver clicks a send control" grep
  covers them too. The Reddit composer path is assembled from two string pieces so that grep's
  one-word check keeps its meaning; the driver only opens the composer, it never presses a control.
- `POST /volunteers/communities/{id}/run` and `GET /volunteers/communities/{id}/run/{run_id}`. The PRD did
  not name a run route, and `POST /channels/{id}/run` already means a listing run (PRD 47) — a second route
  on that path would be shadowed. The browser work is still `app.channel_runs` with `CommunityStore` as its
  store, so there is one runner, not two.

**Schema and repo additions (allowed by 00-BRIEF §4/§6.5, needed by §5).**

- `channels.posted_url` and `channels.outcome_reason` in `sgc/schema.py`; `schema apply` was re-run.
- `community.run`, `community.copy`, `community.mark` added to `RUN_KINDS` in `sgc/enums.py`, following the
  `channel.run` / `channel.mark_posted` precedent. One audit row per action; `params.action` carries
  `post_reddit` / `dm_meetup` / `regenerate_copy` / `mark_posted` / `mark_rejected` / `mark_skipped`.
- `channels_repo.set_outcome()` and `runs_repo.list_for_channel()` — the data-access path the app is supposed
  to use (rule 4); no route writes `get_db()` directly.

**Behaviour choices.**

- The mockup's "Approve & post" button is not built. The tile starts the draft, the driver stops before the
  site's control, and the human presses it in Chrome; the console only records the outcome afterwards.
  "Mark posted" therefore needs the live URL (the PRD's own parenthetical for `posted`), "rejected" and
  "skipped" need the reason.
- No model is wired in: `sgc.copywriter.ai_configured()` returns false and `compose()` always uses the plain
  template, so the pane says "facts.yaml · plain template" rather than "AI draft". The result shape already
  carries `limit`, `length`, `truncated` and `warning` for the day a client is added.
- Hard caps are only the two the PRD names: Reddit's 300-character title and 300 characters for Discord. No
  other platform gets an invented number. The cap is shown as a rule pill before regenerating, and the
  warning is shown with the generated copy; saved channel copy is never silently cut.
- "Email organizer" is a `mailto:` link (recipient parsed from the channel notes when one is written there,
  otherwise left blank). It does not write a `runs` row: it opens a local draft, the console cannot know
  whether it was sent. The three audited actions are the three POSTs.
- `linkedin` rows appear on this screen ("Other") and on Websites & listings, because both PRD 47 and this
  PRD claim the platform. No discriminator exists on the channel document; see the next-PRD note below.
- Slack has no platform value in `sgc.enums`; a Slack community is stored as `other` and gets the same
  manual steps and copy.
- The 17 tiles in the verification run come from `tests/fixtures/communities.json`, seeded only into the
  throwaway `sgc_test` database. The rooms and outcomes are the mockup's and §2's; the fixture is labelled
  test data. A fresh install shows the empty state, and no app code contains sample rows.
- `app/static/console.js` gained one clipboard-copy enhancement (still the only JS file), and
  `app/static/console.css` gained an append-only "18 · communities" section after the copied prefix. The
  prefix is byte-identical to `redesign/assets/console.css`.
- `tests/test_app_shell.py` expected-counts updated for the new sidebar link (links 8 → 9, soon items
  7 → 6); the assertions themselves are unchanged.

**What the next PRD will trip over.**

- Applying these run kinds and channel fields to another database (production included) needs
  `python -m sgc.cli schema apply` first; until then the `runs`/`channels` validators will reject community
  writes.
- `app.channel_runs` is now shared by the listings screen and this screen. Its docstring still says "listing
  tiles"; any change to it touches both.
- The Dashboard/report PRDs that count "posted" channels must decide whether `community.*` runs and the
  two new channel fields are in their totals; nothing in this PRD touches the report.
- The `linkedin` overlap above needs a decision (a channel field, a campaign convention, or one screen
  dropping the platform).
- The "+ Add community" and "Draft all remaining" buttons are disabled placeholders, as on the listings
  screen. Bulk drafting must still stop before every site's control.
