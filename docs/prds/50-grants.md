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
