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

## Execution notes

- **13 tiles vs 9 real listing rows.** The migrated `channels` data has nine listing rows (Idealist,
  VolunteerMatch, Benevity, GeekWire, LinkedIn, Unstop, Devpost, MLH, HackerEarth). The mockup's 13 tiles add
  Eventbrite, Handshake, Craigslist and Nextdoor, which have no channel row. The grid is driven by channel rows,
  so a real database shows its nine. To run §8's `13` check without writing invented rows to a real database,
  `tests/fixtures/listing_channels.json` carries all 13: the nine rows copied from `migration/channels.json`
  plus the four design-only sites, clearly marked as verification fixtures. They are seeded into the
  disposable `sgc_test` only. The four new platform values were added to `CHANNEL_PLATFORMS`.
- **The `sgc` changes are additive.** `channel.run` and `channel.mark_posted` were added to `RUN_KINDS`;
  `last_run_at`/`last_run_id` to the `channels` validator; `runs.get_run/append_step/set_params` and
  `channels.record_run` are new helpers. `python -m sgc.cli schema apply` updates the validators (on production
  it adds two optional fields and two enum values; no data changes).
- **No `app/static/run.js`.** The house rule is one self-hosted JavaScript file, so the 1.5 s poller is a fourth
  enhancement inside `app/static/console.js`. It POSTs the tile form with `fetch`, paints the tile "running" at
  once, then polls `GET /channels/{id}/run/{run_id}` and appends each step to `#run-log` without a reload.
- **The mockup's "continue / bring window forward / cancel" buttons are not built.** §3 defines no resume,
  focus or cancel endpoint. A `needs_human` tile has **Resume**, which starts a fresh run (the persistent Chrome
  profile keeps the login), and **Mark posted** is the separate human confirmation. Bringing the window forward
  would itself need a browser interaction; it is omitted rather than faked.
- **Posted tiles without `target_url`.** Five of the seven posted real rows have an empty `target_url`, so their
  "View post" button is disabled with a title ("No live URL is recorded on this channel."). No URL was invented
  to satisfy the mockup's "every posted tile links to the live URL".
- **Screenshots are filesystem paths.** PNGs are written under the git-ignored `logs/channel-runs/` and the page
  and JSON show the path. No static route serves that directory (it is not in §3's route list).
- **Season, "+ Add site", "Start all remaining".** There is no season field in `channels`; the season bar derives
  the year from `campaign_slug`. The two page-head buttons are rendered disabled with honest titles because they
  are not in §3. The mockup's "a new season starts blank" note is omitted — there is no season reset to claim.
- **Drivers never click anything, not even benign controls.** They fill the first known field for each form and
  otherwise yield `needs_human` saying what the page actually showed. A renamed selector is a human step, not a
  wrong fill. With an empty `target_url`, a driver opens the platform's public start page.
- **The sidebar badge count (3) is not added.** `nav_groups()` would have to query MongoDB on every screen; the
  count is not a §7 criterion. `tests/test_app_shell.py` was updated for the expected nav change: 8 links and 7
  "soon" spans instead of 7 and 8.
- **Verification environment.** `pytest` and the CLI are run from `.venv`; database commands use
  `SGC_MONGODB_URI=mongodb://127.0.0.1:27017/sgc_test` and `SGC_DB_NAME=sgc_test`. Chrome was not running and
  nothing listened on :9222, so the §8 POST returns 202 and the run correctly ends `failed` with
  "Chrome isn't running on :9222 — start it with: …" on the tile; no browser was launched. Offline suite:
  395 passed, 38 skipped. With the local `sgc_test` environment: 433 passed.
- **Seeding for the §8 count** (disposable `sgc_test` only; the fixture loader is intentionally not wired to the
  app):

  ```bash
  export SGC_MONGODB_URI=mongodb://127.0.0.1:27017/sgc_test SGC_DB_NAME=sgc_test
  .venv/bin/python -m sgc.cli schema apply
  .venv/bin/python - <<'PY'
  import json
  from datetime import datetime
  from sgc.repo import channels
  when = lambda v: datetime.fromisoformat(v.replace("Z", "+00:00")) if v else None
  for doc in json.load(open("tests/fixtures/listing_channels.json"))["channels"]:
      item = dict(doc, posted_at=when(doc.get("posted_at")))
      for note in item.get("notes") or []:
          note["at"] = when(note.get("at"))
      channels.upsert_seed(item)
  PY
  ```
- **§8's fourth command and bytecode.** `grep -rn "submit" sgc/channels/` also reads the git-ignored
  `sgc/channels/__pycache__/*.pyc`, where the compiled `stop_before_submit` name matches and cannot be filtered by
  text. Remove that directory before the literal command (as the verification run did); the command's stdout is
  then exactly `no submit clicks`.
- **Known limitation for the next screen.** A server restart in the middle of a run leaves that run's
  `params.state = "running"` and the channel's tile stuck on "running"; a second Start is then a 409. The run is
  written step by step, so the log is not lost, but no startup reconciliation exists in this build.

### Build-lead adjudication, §7.1 and §8's "13" (recorded 2026-12-08)

Decision: **§7.1 passes on mechanism; the number 13 is a design number, not a data number.**

The live production database holds exactly **nine** rows whose platform is in `LISTING_PLATFORMS` — benevity,
devpost, geekwire, hackerearth, idealist, linkedin, mlh, unstop, volunteermatch — all under campaign
`volunteer-channels-2026`. The mockup's grid also draws Eventbrite, Craigslist, Nextdoor and Handshake, which
have no rows in any collection. So a row-driven screen renders **9** tiles on real data, and the §8 `grep -c
class="ltile` expectation of 13 can only be reached by seeding the four design-only platforms.

Verified by the build lead against a disposable local database seeded from `tests/fixtures/listing_channels.json`
(9 real rows + the 4 design-only sites): 13 tiles, and the header reconciles exactly with them — `7 of 13 posted`
and `0 need you · 1 failed · 3 not started · 2 skipped` against 7 posted / 1 failed / 3 new / 2 skipped tiles.
That is the criterion: the counts match the tiles, whatever the tiles are. Adding the four platforms to
`CHANNEL_PLATFORMS` means they render the moment a row exists; "+ Add site" is deliberately not built because
§3 defines no endpoint for it.

Also verified live: `POST /channels/handshake/run` returns 202 with Chrome absent and writes a `channel.run`
row whose step reads `Chrome isn't running on :9222 — start it with: /usr/bin/google-chrome
--remote-debugging-port=9222 --user-data-dir=~/.config/sgc-listings about:blank` — a readable sentence, not a
500. `grep -rn submit sgc/channels/ | grep -v stop_before_submit` prints `no submit clicks`. The drivers do
`.goto` and `.fill` and never call `.click` at all, so the last action before a human takes over is the
screenshot. Production was read only: 26 channel rows, zero `channel.run` rows, zero `last_run_at` fields.

Note for whoever runs the literal §8 grep: it also matches `sgc/channels/__pycache__/*.pyc`. Clear that
git-ignored directory first or grep emits binary-file warnings to stderr (stdout is still `no submit clicks`).
