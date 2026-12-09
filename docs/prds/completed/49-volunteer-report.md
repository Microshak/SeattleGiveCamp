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

---

## Execution notes

Implemented 2026-12-08. New: `sgc/reporting.py`, `app/routes/report.py`,
`app/templates/volunteers/report.html` + `_report_{overview,email,signups,types,rows}.html`,
`app/templates/partials/svg_line.html` + `svg_bars.html`, `tests/test_reporting.py`,
`tests/fixtures/volunteer_report_demo.json` (a **labelled synthetic demo dataset**, not production
data). Edited: `app/main.py` (router), `app/templating.py` (the Report nav link),
`app/routes/settings.py` + `app/templates/settings/facts.html` + `sgc/facts.py` + `facts.yaml` (the
volunteer target), `app/routes/volunteers.py` + `app/roster_stores.py` + `sgc/repo/people.py` +
`app/templates/volunteers/roster.html` (a read-only ticket filter), `tests/conftest.py`,
`tests/test_app_shell.py` (link/soon counts move 9/6 → 10/5).

### Deviations, all deliberate

1. **`event.volunteer_target` is `null` in `facts.yaml`.** The PRD says the sources disagree (100 in
   the generated deck, 251 in the campaign documents) and forbids hardcoding either, so the fact is
   added with no value, the pydantic `Event` field is optional, and the Facts screen now has a
   "Volunteer signup target" field with its "Used by" line. The report renders **target not set** and
   computes no percentage until a human resolves the number. This is BRIEF rule 5 applied to a
   disputed fact, not an omission — `tests/test_reporting.py` exercises both branches.
2. **Where signups come from.** The nine collections have no GiveButter import, and neither the
   `people` sheet import nor the ledger carries a ticket type or a registration date. The screen
   therefore defines a signup as a `people` row with the `volunteer` role **and**
   `attributes.ticket_type` (the GiveButter "Ticket Type" column), dated by `attributes.signup_at`
   (the "Date (UTC)" column). On a database without those attributes the Signups and Volunteer-types
   tabs show their empty state, which names the import that fills them. 38/251 cannot be reproduced
   from the ledger alone; the PRD's "sanity-check against the real database" was therefore not run
   against production (see Verification).
3. **A `ticket` filter on `/volunteers`.** §7.6 requires the signup and type numbers to open the
   rows that produced them; the roster's filters could not express "volunteer with a ticket type".
   The roster gains a read-only `?ticket=` filter (+ a select in its toolbar), fed only from
   `sgc.reporting.TICKET_TYPES` — the URL never reaches the query as free text. No cell, column or
   write path changed.
4. **The "rows behind this number" view lives on the report, not on the campaign queue.** The queue
   is audience-centric (it lists queued and skipped people too) and cannot show "exactly the rows
   with status X" for a programme-wide number. Each headline number opens a table inside the tab
   that owns it (`?tab=n&rows=sent|delivered|replied|bounced|suppressed|signups|channels`, plus
   `template=` and `day=`), with a server-side pager. That is the "filtered view that shows exactly
   those rows" §7.6 asks for.
5. **Mockup content that was not built.** "Open the old deck" and "Export PDF" are not buildable in
   a local console (there is no PDF writer and the old deck is a static file): the primary action is
   the PRD's `Download CSV`, plus a link to the roster. The "2026" pill is omitted because no year is
   a fact for this report and the ledger spans campaigns. "What's next", "The Alumni anomaly" and
   "What it means for teams" are sample/derived content owned by other PRDs; the slots carry the
   honest "What this tab can't tell you", "How this table is counted" and "How a signup is counted"
   cards instead. All other markup and class names are ported (`vtabs`/`tabs`/`panels`, `stat`,
   `card`, `tbar`, `chartbox`, `chartaxis`, `need`-style rows, `check`).
6. **"Signups attributed" is labelled "Signups (email match)".** There is no click or landing-page
   tracking, so the only join available is the signup's address appearing among a template's
   recipients. The column and the card footer say so; no causal claim is made.
7. **Unsubscribe rate is campaign-level.** A suppression records `campaign_slug`, not a template, so
   the rate is the rate of the campaigns that used the template — stated in the card footer.
8. **Two charts.** The mockup's 113-point cumulative chart is the Signups line (§2); §3's "time
   series of sends per day" is a bar chart on Overview. Both are inline SVG generated in
   `sgc.reporting`; `sparkline(values, width, height)` returns the line's path data.
9. **The report is programme-wide.** Like the mockup (3,899 across six audiences), "Emails sent"
   counts every email ledger row, not one campaign's rows; the Email tab groups those same rows by
   template as §3 specifies.
10. **`sgc/reporting.py` gained helpers beyond §6's six names**: `signup_rows`, `signup_series`,
    `signup_summary`, `chart_for_series`, `line_chart`, `bar_chart`, `line_points`, `cumulative`.
    They keep the geometry out of Jinja; the six required functions are unchanged in name and
    purpose.

### The data contract the next PRD inherits

- `people.attributes.ticket_type` — GiveButter "Ticket Type"; canonical labels and accepted aliases
  are `sgc.reporting.TICKET_TYPES`. Anything else counts as `Other` (kept so percentages still sum).
- `people.attributes.signup_at` — an ISO date or datetime; undated signups count in the total and are
  reported as "cannot be placed on the line".
- A signup is `roles: ["volunteer"]` **and** a ticket type. The roster count and the report agree by
  construction: both use the same rule, and the report links to
  `/volunteers?stage=volunteer&ticket=<label>`.
- `sent` = `sent` + `delivered` + `replied` (one status per row); `bounced` = `bounced`; `failed` is
  its own number and is not a bounce.
- A template row is keyed by `outreach.template.template_file`, then `.id`, then `.subject`, else
  "no template recorded".

### Verification

§8 was run against the disposable local MongoDB (`mongodb://127.0.0.1:27017/sgc_test`) seeded from
`tests/fixtures/volunteer_report_demo.json`, with the repository `facts.yaml` (target `null`).
`pytest` was invoked as `.venv/bin/python -m pytest` per the environment note. The target-set branch
was additionally rendered from a temporary facts file with `volunteer_target: 251`: **38 of a 251
target · 15.1% · 213 still to go**, and the proportional projection in "At the target" reads ~165
technical volunteers. The production Atlas cluster was not read, written or connected to.


**Superseded in part by PRD 54 (2026-12-08).** §7.5 read "curl of the page contains `<svg` and no `<script`".
That was true when this PRD shipped and is no longer literally true: PRD 54 puts the ✦ Ask assistant on *every*
page, so the report page now carries exactly one `<script>` — the single shared self-hosted `console.js` with a
defer, no inline script and no CDN.

The substance of §7.5 is unchanged and still verified: the charts are server-generated inline `<svg>`, the page
makes no external requests, and nothing on the report needs JavaScript to render or switch tabs. PRD 54 scoped
this PRD's own assertion to "exactly one shared tag, no inline and no external" rather than deleting it.
