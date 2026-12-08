# PRD 46 · Campaign pipeline — queue, pace and the approval gate

| Status | Version | Depends on | Size |
|---|---|---|---|
| Ready | 1.0 | PRD 43, 44, 45. PRD 41 for facts. (read `00-BRIEF.md` first) | ~2 days |

**Goal.** Tabs 3 and 4: set the pace, see the time-to-send it implies, then approve and let a worker send one
message at a time, inside a daily window, with a claim lock that makes a duplicate send impossible.

---

## 2 · Context you need

- **The pipeline already exists in script form.** `GMailer/send_org_emails.py` claims each recipient by writing
  a unique `event_key` into `outreach`, sends, then confirms on the same document. That claim is the lock and it
  works. Reuse the mechanism; do not invent a queue broker.
- `outreach` has a unique index on `event_key`. Two workers racing on the same recipient means one insert wins
  and the other gets `DuplicateKeyError` — that is the concurrency model. There is no job server.
- State machine (`campaigns.state`): `draft → needs_review → approved → queued → sending → sent`. Also
  `paused`, `cancelled`. Only `approved` may be queued; only `queued` may send.
- Pace is **per campaign**: `delivery.interval_seconds` (default 600), `window_start`/`window_end`
  (`08:00`/`20:00`), `start_at`. The old scripts hardcoded the delay; `.env.alumn` used 1160 s and
  `.env.volunteer` 1300 s, so the setting is real and per campaign.
- Time-to-send must be computed and shown before approval: `count × interval`, plus the window constraint
  (sends stop outside the window and resume next day). Show both numbers: continuous and windowed.
- The 2026 nonprofit campaign at 1,300 s = **42 days** continuous for 2,804 rows. That number on screen is the
  point of this tab.
- Mockups: `redesign/volunteer-campaign.html` tabs 03 and 04.

## 3 · In scope

- `GET /volunteers/campaigns/{slug}` tabs 3 and 4.
- `POST /campaigns/{slug}/delivery` — interval, window, start; validates `interval >= 60`, `window_start <
  window_end`, `start_at` not in the past.
- `POST /campaigns/{slug}/state` — the only transition endpoint: `submit_for_review`, `approve`, `start`,
  `pause`, `resume`, `cancel`. Illegal transitions return 409 with the legal set.
- `GET /campaigns/{slug}/estimate` — JSON `{count, interval, continuous_hours, windowed_days}` used by the tab
  (and by the assistant in 54).
- **The worker**: `python -m app.worker` — a loop that, every 5 s, picks one `queued`/`sending` campaign whose
  `start_at` has passed and whose window is open, takes the next unsent member, claims it with `event_key`,
  sends via the existing mailer function, writes the result, and sleeps `interval_seconds` before the next.
- Claim key: `f"{campaign.slug}:{member_kind}:{member_id}"`, hashed to a stable 40-char key. Document where it
  is generated; it must be deterministic so a retry cannot double-send.
- Send result handling: success → `outreach.status="sent"`; a hard bounce or complaint → insert into
  `suppressions` and mark the campaign's remaining queue unchanged (one recipient halts, not the run).
- `runs` gets one row per worker pass with counts and duration.
- `tests/test_pipeline.py` — state machine table, estimate maths, claim idempotency, window gating, bounce
  suppression. **No test may send real email**; inject a fake sender.

## 4 · Out of scope

Any inbound/reply handling (there is no Inbox in this design). Retries with backoff beyond "leave it queued".
Multiple workers. Scheduling beyond the campaign's own window. Do not build a generic job framework.

## 5 · Data

`campaigns.state`, `campaigns.delivery`, `outreach` (insert claim + update result), `suppressions` (insert on
bounce), `runs` (one row per pass).

## 6 · Build

1. `sgc/pipeline.py` — pure state machine: `can_transition(state, event)`, `next_send_at(campaign, now)`,
   `estimate(count, interval, window)`.
2. `sgc/claim.py` — `claim_key(campaign_slug, kind, id)`, `claim(db, key, payload)` returning the inserted id or
   `None` when already claimed.
3. `app/routes/pipeline.py` — delivery + state endpoints + estimate.
4. `app/worker.py` — the loop; `--once` flag for tests and for a manual nudge.
5. `app/templates/campaigns/_delivery.html`, `_queue.html`.
6. Tests, with a `FakeSender` in `tests/fixtures`.

## 7 · Acceptance criteria

1. Tab 3 shows the interval in both seconds and human terms, the window, the start date, and a computed
   time-to-send that updates when any of the three change, showing both continuous and window-constrained
   figures.
2. `2,804 × 1300 s` displays **42 days**, not "42.19d" and not a blank.
3. `Approving` without a template, or with an error-level check from PRD 45, returns 409 and says which check
   failed.
4. An illegal transition (`draft → sending`) returns 409 listing the legal events from the current state.
5. The worker sends exactly one message per `interval_seconds`, and outside the window it sends none.
6. Running two workers concurrently against one campaign sends **each recipient exactly once** (test with a
   fake sender and a threaded claim test).
7. A bounced address produces one `suppressions` row with `reason="bounce"` and does not stop the run.
8. `runs` contains one row per worker pass with `sent`, `skipped`, `failed` counts.
9. Killing the worker mid-run and restarting does not re-send anyone already claimed.
10. `pytest -q` passes with **no network access**; the suite must not require SMTP.

## 8 · Verification

```bash
python3 -m pytest tests/test_pipeline.py -q
python3 -c "
from sgc.pipeline import estimate
for n, i in ((128, 600), (2804, 1300), (344, 120)):
    print(n, i, estimate(n, i, ('08:00','20:00')))"
python3 -m app.worker --once --dry-run     # reports what it would send, sends nothing
```

## 9 · Done means

A campaign can be approved, started and completed by a process that cannot send twice to the same person, at a
pace you chose and can see the cost of beforehand — and the button that starts it is on the campaign, not on a
status screen.
