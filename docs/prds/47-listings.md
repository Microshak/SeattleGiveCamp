# PRD 47 · Websites & listings — actionable channel tiles

| Status | Version | Depends on | Size |
|---|---|---|---|
| Ready | 1.0 | PRD 40. Reads `sgc/repo/channels.py`. (read `00-BRIEF.md` first) | ~2 days |

**Goal.** A grid of tiles, one per volunteer listing site, where clicking a tile **does the thing**: opens a
real Chrome, drives the listing form, and stops one step short of submit so you can check it and press the
button yourself.

---

## 2 · Context you need

- `channels` has 26 rows: 7 posted, 5 sent, 7 drafted, 2 rejected, 5 skipped. Status enum:
  `new, linked, drafted, ready, sent, posted, rejected, skipped`. Platforms include `idealist`,
  `volunteermatch`, `benevity`, `geekwire`, `reddit`, `meetup`, `discord`, `linkedin`, `other`.
- The listing sites in scope: Idealist, VolunteerMatch, Benevity, GeekWire, Handshake (all "volunteer" category
  listings). The 2026 run had **GeekWire blocked by reCAPTCHA** and Benevity needing a login — both must be
  represented honestly in the UI (a "needs a human" state), not silently failing.
- Browser technique that already works in this repo: **real Chrome over CDP** (see `Consulting/browser.py`).
  Use it, not raw Playwright's bundled Chromium: the profile persists logins between runs, which is the whole
  reason the logged-in sites work at all.
- Rule 3 of the BRIEF: **never submit**. The browser fills, screenshots, and stops.
- Mockup: `redesign/volunteer-listings.html` (13 tiles, `button` + `meta` per tile, a status chip and a
  `.runlog` panel on the right).

## 3 · In scope

- `GET /volunteers/listings` — the tile grid from the mockup, grouped by state, with counts.
- `POST /channels/{id}/run` — start a run for one tile. Returns a run id immediately; the work happens in a
  background thread (FastAPI `BackgroundTasks` is enough, no Celery).
- `GET /channels/{id}/run/{run_id}` — JSON status: `queued|running|needs_human|ready|failed`, the step list
  with timestamps, a screenshot path when one exists.
- `sgc/browser.py` — CDP session helper: `connect()`, `new_page()`, `screenshot(name)`, `fill(selector, text)`,
  `stop_before_submit()`. Raises `BrowserUnavailable` with a readable message when Chrome is not running.
- Per-platform drivers in `sgc/channels/idealist.py`, `volunteermatch.py`, `benevity.py`, `geekwire.py`,
  `handshake.py` — each a `run(page, channel, facts)` generator yielding steps so the UI can show progress.
  When a driver meets a captcha or a login wall: `yield Step("needs_human", "GeekWire shows a reCAPTCHA — finish
  this one in the browser")` and stop.
- `GET /channels/{id}/copy` — the listing copy for that channel, generated from `facts.yaml` (title, blurb,
  URL). Reuse whatever `volunteer_campaign` already generates if it exists; otherwise compose from facts.
- Every run writes a `runs` row (`kind="channel.run"`) and updates `channels.status` only on a **human**
  confirmation (`POST /channels/{id}/mark-posted`).
- `tests/test_channels_ui.py` — routes, state transitions, and a fake driver that never touches Chrome.

## 4 · Out of scope

Posting to social networks (PRD 48), scraping new listing sites, any scheduler, and any auth/captcha solving.
If a site needs a captcha it is a human step, stated on the tile.

## 5 · Data

`channels` (status, last_run_at, last_run_id), `runs` (one row per run with steps), `facts.yaml` (read).

## 6 · Build

1. `sgc/browser.py` (CDP).
2. `sgc/channels/base.py` — `Step`, `Driver` protocol, `run_sequence()`.
3. Five drivers.
4. `app/routes/channels.py`.
5. `app/templates/channels/listings.html`, `partials/tile.html`, `partials/runlog.html`.
6. `app/static/run.js` — poll `GET .../run/{id}` every 1.5 s and append steps. ~40 lines.
7. Tests with `FakeDriver`.

## 7 · Acceptance criteria

1. The grid shows every listing channel with its status; the counts in the header match the tiles.
2. Clicking a tile with `new` status starts a run and the tile immediately shows "running".
3. The run log shows the ordered steps with timestamps as they happen, without a page reload.
4. A driver that hits a login wall yields `needs_human` with a sentence explaining exactly what to do; the tile
   chip turns amber and the run stops — it does not retry in a loop.
5. Nothing ever presses the site's submit button: a test asserts the driver's last action is a screenshot, and
   the code contains no click on a selector matching `/submit|publish|post/i`.
6. Chrome not running produces a readable error on the tile ("Chrome isn't running on :9222 — start it with …"),
   not a 500.
7. Marking a channel posted is a separate human action and writes the status change + a `runs` row.
8. `pytest -q` passes without Chrome installed (all browser tests use the fake driver).

## 8 · Verification

```bash
python3 -m pytest tests/test_channels_ui.py -q
curl -s http://127.0.0.1:8100/volunteers/listings | grep -c 'class="ltile'      # 13
curl -s -X POST http://127.0.0.1:8100/channels/<id>/run -o /dev/null -w '%{http_code}\n'   # 202
grep -rn "submit" sgc/channels/ | grep -v "stop_before_submit" || echo "no submit clicks"
```

## 9 · Done means

Thirteen listing sites are tiles you can act on, each one either posts for you or tells you exactly why a human
has to finish it — and nothing goes live without a person pressing the final button.
