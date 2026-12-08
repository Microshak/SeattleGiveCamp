# PRD 49 · Volunteer report — the reading half of the campaign

| Status | Version | Depends on | Size |
|---|---|---|---|
| Ready | 1.0 | PRD 43, 44, 46 (data). Works with empty data. (read `00-BRIEF.md` first) | ~1 day |

**Goal.** A report on the volunteer campaign as it actually performed: how many were reached, what the email
did, who signed up, and what kind of volunteer they are — four tabs, one honest number per question.

---

## 2 · Context you need

- Inputs: `outreach` (one row per send, with status and timestamps), `people` (268 rows with roles and, where
  known, a signup stage), `channels` (26 by-platform sends/posts), and `suppressions`.
- Real figures to sanity-check against: 3,918 sends total on the nonprofit programme; the volunteer campaign
  reached **38 signups against a target of 251** in the 2026 run. Ticket mix from the signups: **25 Technical,
  6 PM, 4 Non-technical, 3 Designer**. If your report shows something wildly different from these on the real
  database, you have joined the wrong thing.
- **The target number is disputed.** `volunteer_campaign/report_data.js` says 100; the campaign documents say
  251. Do not hardcode either — read the target from `facts.yaml` (`event.volunteer_target`) and render
  "target not set" when it is null. Note this in Execution notes.
- The chart in the mockup is a **hand-built inline SVG with 113 real data points** — no chart library, no CDN.
  Keep it that way: generate the SVG server-side from the data.
- Mockup: `redesign/volunteer-report.html` — four CSS-only tabs: Overview / Email / Signups / Volunteer types.

## 3 · In scope

- `GET /volunteers/report` — four tabs, each a server-rendered block (CSS-only tabs, no JS):
  - **Overview** — sent, delivered, opened (if known), replied, bounced, suppressed; signups vs target; time
    series of sends per day as inline SVG.
  - **Email** — per-template performance: sent, replies, signups attributed, unsubscribe rate.
  - **Signups** — funnel from send → click (if tracked) → signup; the 38/251 figure with its honest caveat.
  - **Volunteer types** — the ticket mix (Technical / PM / Non-technical / Designer) as bars, with counts.
- `sgc/reporting.py` — pure aggregation functions taking rows, returning dicts. No DB access inside; the route
  fetches, the module counts. This keeps the tests offline and fast.
- `GET /volunteers/report.csv` — the same numbers, one row per metric, for pasting into a board deck.
- Every number links to the filtered view that produced it (roster filtered, or campaign queue).
- Empty database renders "no data yet" per tab, with the one line that explains what fills it.
- `tests/test_reporting.py` — aggregations on fixtures: zero rows, one row, a partial month, a bounce, an
  unsubscribe mid-campaign.

## 4 · Out of scope

Open/click tracking pixels (no outbound tracking exists — say so rather than inventing a number). Email
deliverability dashboards. Anything that needs an external analytics service. Comparisons across years.

## 5 · Data

Read-only: `outreach`, `people`, `channels`, `suppressions`, `campaigns`, `facts.yaml`.

## 6 · Build

1. `sgc/reporting.py` — `overview(rows)`, `by_template(rows)`, `funnel(rows, people)`, `types(people)`,
   `daily_series(rows)`, `sparkline(values, width, height)` returning SVG path data.
2. `app/routes/report.py`.
3. `app/templates/volunteers/report.html` + `_report_{overview,email,signups,types}.html`.
4. `app/templates/partials/svg_bars.html` and `svg_line.html` — small macros, no library.
5. Tests.

## 7 · Acceptance criteria

1. Four tabs switch with CSS only (no JavaScript) and each renders without data errors on an empty database.
2. With the fixture dataset, **every count on the page equals the count from a direct query** — the test asserts
   the totals, not the formatting.
3. The signup figure is shown against the target from `facts.yaml`; when the target is null the page reads
   "target not set" and no percentage is computed.
4. The types tab shows the four ticket types with counts and percentages summing to 100% (±0.1 for rounding).
5. The daily chart is an inline `<svg>` with no external requests; `curl` of the page contains `<svg` and no
   `<script`.
6. Every headline number is a link to a filtered view that shows exactly those rows.
7. `report.csv` returns `text/csv` with a header row and one row per metric.
8. With zero `outreach` rows every tab shows its empty state and no division-by-zero artifacts (`nan`, `inf`,
   `--`).
9. `pytest -q` passes offline.

## 8 · Verification

```bash
python3 -m pytest tests/test_reporting.py -q
curl -s http://127.0.0.1:8100/volunteers/report | grep -c '<svg'
curl -s http://127.0.0.1:8100/volunteers/report | grep -c '<script'    # 0
curl -s http://127.0.0.1:8100/volunteers/report.csv | head -3
```

## 9 · Done means

Someone can answer "did the volunteer campaign work?" from one screen, see the honest 38 against whatever the
target actually is, and follow any number back to the rows behind it.
