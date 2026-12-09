# PRD 50 · Grants — cards by month, and the form that fills itself

| Status | Version | Depends on | Size |
|---|---|---|---|
| Ready | 1.0 | PRD 40, 41 (`facts`), 47 (CDP browser helper). (read `00-BRIEF.md` first) | ~2 days |

**Goal.** Grants as tiles grouped by the month the application is due, and a "Fill form" action that opens the
funder's portal in real Chrome, types the answers from `facts.yaml` and the programme's own numbers, attaches
the documents — and stops before submit.

---

## 2 · Context you need

- There are **no grant records in the database today**. This PRD creates the collection and the screen; the
  data is entered by the user. Seed nothing except what the repo actually knows: two reporting obligations,
  **TEEEM progress report due 2027-02-28** and **TEEEM final report due 2027-06-30**.
- A grant row is either an **application** (a form to fill) or a **report** (money already committed that has to
  be accounted for). Reports belong in the same calendar — missing one claws back money.
- The month grouping is the design decision: deadlines cluster, so a tile board by month shows the crunch.
- Filling a form needs: legal name, EIN **47-2723225**, 501(c)(3) status, address (from `facts.yaml`); programme
  numbers from the ledger (organisations reached, volunteers, campaigns run); and long-form answers (mission,
  narrative, budget) that live once in a **grant profile**, not per form.
- Mockup: `redesign/grants.html`. Tile carries funder, purpose, amount, required field/document count, days
  remaining (amber inside 7 days), and one action.
- Rule 3 of the BRIEF: **never submit**. The driver stops at the submit button and says so.

## 3 · In scope

- New collection `grants` in `sgc/schema.py`:
  `slug, funder, purpose, amount, kind: application|report, due_date, status, url, required_fields,
  required_docs, application{sent_at, submitted_at, decision, awarded_amount}, report{period, due_date,
  submitted_at}, notes`.
  Enum `GRANT_STATUS = draft, filling, ready, submitted, awarded, declined, overdue, report_due, reported`.
- `GET /money/grants` — tiles grouped by `YYYY-MM` of `due_date`, current month highlighted, per-month count and
  total money, stat row (Open applications / Due this month / Drafted / Reports owed).
- `POST /money/grants` (create), `POST /money/grants/{slug}/field` (inline edit), `POST .../status`.
- `GET /money/grants/{slug}` — detail: what the form asks, the profile answers it will use, documents attached,
  history.
- `POST /money/grants/{slug}/fill` — CDP run: open `url`, fill from profile, screenshot, **stop before submit**.
  Same job/step model as PRD 47; reuse its `runlog` UI.
- `GET /money/grants/profile` + `POST` — the long-form answers (mission, narrative, budget, outcomes) stored in
  `settings` under `grant_profile`, plus the document library (file names + paths under `Fundraising/grants/`).
- Overdue computation: `due_date < today` and status not in (`submitted`, `awarded`, `reported`) → `overdue`,
  surfaced on the tile and in the stat row.
- `tests/test_grants.py` — grouping by month, overdue logic, status transitions, fill job with fake driver.

## 4 · Out of scope

Scraping funder databases to discover grants, deadline reminders by email, multi-user approvals, and any
submission automation. Award accounting belongs to whoever keeps the books — record the award amount, do not
reconcile it.

## 5 · Data

New `grants` collection; `settings.grant_profile`; `runs` (one per fill); `facts.yaml` (read).

## 6 · Build

1. `sgc/schema.py` — `GRANTS` spec + indexes on `due_date`, `slug` (unique), `status`.
2. `sgc/enums.py` — `GRANT_STATUS`, `GRANT_KINDS`.
3. `sgc/repo/grants.py` — CRUD, `due_in_month()`, `overdue()`.
4. `sgc/grants/fill.py` — the CDP driver, with `answers_from(profile, facts, ledger)`.
5. `app/routes/grants.py`.
6. `app/templates/grants/list.html`, `detail.html`, `profile.html`, `partials/grant_tile.html`,
   `partials/month_header.html`.
7. Tests.

## 7 · Acceptance criteria

1. Tiles are grouped by month of `due_date`, in chronological order, with a header per month showing the count
   and the summed amount.
2. The current month is visually distinguished; a grant due within 7 days shows its days-remaining in amber.
3. A report (kind `report`) renders in its month with `report_due`, and its action is `Open report`, never
   `Fill form`.
4. The TEEEM obligations appear on 28 Feb 2027 and 30 Jun 2027 when seeded from the CLI (`sgc.cli grants seed`),
   and that seed inserts **only** those two rows.
5. Changing a due date moves the tile to the other month without a reload (form post + redirect is fine).
6. `fill` opens the URL in Chrome, fills the profile answers, screenshots, and reports `ready` — the run log's
   last step is "stopped before submit".
7. A grant with `url: null` shows a disabled `Fill form` with the reason "no form URL recorded".
8. Overdue grants are counted in the stat row and styled distinctly.
9. `pytest -q` passes without Chrome (fake driver) and without a database (repo mocked).

## 8 · Verification

```bash
python3 -m pytest tests/test_grants.py -q
python3 -m sgc.cli grants seed            # inserts exactly the two TEEEM reports
curl -s http://127.0.0.1:8100/money/grants | grep -c 'class="mgroup'   # one per month with grants
curl -s http://127.0.0.1:8100/money/grants | grep -i 'Feb 2027\|February 2027'
```

## 9 · Done means

Every funder and every reporting obligation is in one calendar, the crunch is visible a month before it bites,
and filling a form is a button that types 20 fields correctly and hands you the last click.

## Execution notes

Executed 2026-12-08 against the disposable local `mongodb://127.0.0.1:27017/sgc_test` (never the
repo `.env` Atlas cluster). `pytest` and the CLI were invoked through the repo `.venv`
(`.venv/bin/python -m pytest`, `.venv/bin/python -m sgc.cli`) because that is where the
dependencies are installed; `ruff` was the global binary.

**Added beyond §6, and why**

- `app/grant_stores.py` — the store plus the pure view models, following the
  `app/channel_stores.py` precedent. It keeps the route thin and lets the offline tests replace one
  dependency instead of reaching into the repository.
- `app/grant_runs.py` — the background fill job. §6 says "same job/step model as PRD 47"; this is
  `app/channel_runs.py`'s idiom reused for grants, not a second model.
- `sgc/grants/seed.py` — TEEEM's two rows, so `sgc.cli grants seed` is the only writer and no date
  reaches a template. It is idempotent: a second run inserts 0 and reports the two as existing.
- `sgc/browser.py` gained `set_input_files` (additive). The goal says the driver attaches the
  documents; attaching is not sending and the module still has no click method.

**Decisions where the PRD left a choice**

- **Overdue is computed, never written by a GET** (`sgc.repo.grants.effective_status`), per BRIEF
  rule 2. `overdue` is also a legal stored value because §3 lists it in the enum.
- **Reports are seeded with `amount: null`.** The month header shows the sum of the amounts
  actually entered; a month whose rows have no amount says "no amount recorded" rather than "$0".
  The two TEEEM rows name a due date and nothing else — no period, amount, URL or field list is
  invented, so their tile reads "reporting obligation" instead of the mockup's sample
  "5 sections · outcomes table".
- The mockup's four stat cards are kept. When any grant is overdue the "Open applications" card
  additionally carries the overdue count and switches to the red tone; overdue tiles get
  `.ltile.overdue` and a red `.due.over` (one appended section in `app/static/console.css`; the
  copied prefix is byte-identical and `redesign/assets/console.css` is untouched).
- The mockup's segmented filter is GET navigation (`?filter=`), so it never mutates.
- A fill records `filling` while the thread runs and `ready` when the driver stops; a failed or
  needs-human run puts the previous status back.
- The day count is shown as `15 Dec · 7 days left` in amber (`.due.hot`) inside seven days, and
  `1 Dec · 7 days overdue` in red (`.due.over`) afterwards.

**Verification limits**

Chrome is not running on :9222 and verification must not drive a live funder portal, so §7.6 was
exercised with the scripted fake driver and a recording fake session (§7.9): the ordered steps end
with "stopped before submit", the screenshot path lands on the run, and no driver calls a click.
The browser-unavailable path is covered too, producing the readable
"Chrome isn't running on :9222 — start it with:" message. The real CDP path against an actual
funder form was therefore not run end to end.

**Existing tests updated (each a consequence of a tenth collection or the seed; no assertion was
deleted)**

- `tests/test_schema.py` — 9 → 10 collections and `len(report.collections) == 10`.
- `tests/test_backup.py` — the data screen's live inventory is now "10 collections · 33 indexes"
  and `>= 10` inventory rows.
- `tests/test_facts.py` — the "no event year in code" guard exempts exactly `sgc/grants/seed.py`
  for the year needle only: TEEEM's reporting dates happen to fall in the event year but are grant
  deadlines, not the event year. The EIN and donate-URL needles are still checked there.
- `tests/test_app_shell.py` — 11 nav links and 4 "soon" items; Grants is a link.

**What the next PRD will trip over**

- `COLLECTIONS` has ten entries, not nine; anything that hardcodes 9 (docs, tests, copy) needs the
  new count. The data screen computes it, but `tests/test_backup.py` asserts the exact string.
- `tests/test_facts.py` allows the literal event year only in `sgc/grants/seed.py`; another PRD
  needing a 2027/2028 literal must extend that exemption with the same reasoning.
- `tests/test_mcp_readonly.py` rejects the word "restore" anywhere in `app/`; a docstring that says
  "restores" will fail the suite (say "puts back").
- `app/grant_stores.py` imports `iso`/`step_view` from `app/channel_stores.py` so both run logs use
  the same renderer; changing those helpers changes the grants pages too.
- `console.js`'s `startRun` now runs without a `.ltile` ancestor, and a terminal run whose JSON has
  no `tile` reloads the page once. A future run page that wants in-place painting should return a
  `tile` payload.
- `facts.yaml` has no street address (and no city), so a fill omits the address and the detail page
  warns about it. Until Facts is filled in, every grant form will be missing the address.
