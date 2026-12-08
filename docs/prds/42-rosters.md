# PRD 42 · Rosters — volunteers and nonprofits, editable in place

| Status | Version | Depends on | Size |
|---|---|---|---|
| Ready | 1.0 | PRD 40 (shell). Reads `sgc/`. (read `00-BRIEF.md` first) | ~2 days |

**Goal.** Two roster screens — Volunteers (268 people) and Nonprofits (6,417 organizations) — rendered from
Mongo, editable cell by cell, with import, add and delete. This is the read/write spine every list and campaign
audience is built on.

---

## 2 · Context you need

- Data already exists: `people` (268 rows: 128 volunteers, 268 alumni) and `organizations` (7,342 rows across
  kinds; 6,417 are `kind: nonprofit` — 6,193 WA, 224 OR; 6,413 have an email).
- Repos exist and are tested: `sgc/repo/people.py`, `sgc/repo/organizations.py`. Use them; do not write raw
  queries in routes.
- Mockups: `redesign/volunteers.html` (roster, editable spreadsheet) and `redesign/nonprofits.html`. The design
  rule is **every cell is editable in place** and **every number is a link** to a filtered view.
- Columns on the volunteer roster (from the mockup): Name, Email, First year, Stage, plus bulk actions.
- Columns on the nonprofit roster: Organization, City, Email, IRS status (Active / Delinquent / Merged), Stage.
- Sorting, filtering, and paging must work server-side. 6,417 rows is too many to render at once.

## 3 · In scope

- `GET /volunteers` — roster with server-side sort, filter (`?stage=`, `?year=`, `?q=`), and paging (`?page=`,
  100 rows). Counts in the header are links that set the filters.
- `POST /volunteers/{id}/field` — update one field. Body: `field`, `value`. Returns the rendered `<td>` so the
  page does not reload. Validates against the schema enum; 422 on a bad value.
- `POST /volunteers` — add one person (name + email minimum).
- `DELETE /volunteers/{id}` — remove, with a confirm page listing what else references them (campaigns, sends).
- `POST /volunteers/import` — upload a CSV (`python-multipart`), map columns on a confirm screen, show a
  **dry-run diff** (`12 new, 3 updated, 1 duplicate`) before writing anything.
- The same five routes for `/nonprofits`, backed by `organizations`.
- `GET /nonprofits/notes` — the provenance screen from `redesign/nonprofit-notes.html`: where the list came
  from, what is unreliable. Content is markdown stored in `settings` under key `nonprofit_notes`.
- `tests/test_rosters.py` — routes against a fake repo, CSV mapping, field validation, 422s.

## 4 · Out of scope

Lists and segmentation (PRD 44), campaigns (43), sending, the cross-cutting "Organizations" screen (it was
removed from the design on purpose — see `redesign/` nav). Do not build a generic CRUD framework; two rosters
is not a framework.

## 5 · Data

Reads/writes `people` and `organizations` as defined in `sgc/schema.py`. No new collection. If a column you
need does not exist, add it to `sgc/schema.py` and re-run `python -m sgc.cli schema apply` — record that in
Execution notes.

## 6 · Build

1. `app/routes/volunteers.py` — replace the PRD 40 placeholder with the real screen.
2. `app/routes/nonprofits.py`.
3. `app/templates/volunteers/roster.html`, `app/templates/nonprofits/roster.html`,
   `app/templates/nonprofits/notes.html`, plus `partials/cell.html` (the one editable cell, reused).
4. `app/static/console.js` — **the project's first JavaScript**, and only this: a ~40-line module that PATCHes
   a cell on blur/Enter, swaps the returned `<td>`, and shows a 2-second "saved" tick. Progressively enhanced:
   without JS the cell is a normal form that POSTs and redirects.
5. `app/templates/partials/pager.html`.
6. Tests.

## 7 · Acceptance criteria

1. `/volunteers` renders 100 rows per page from Mongo, with the real total (268) in the header.
2. Clicking a count chip (e.g. "128 volunteers") sets the filter and the table shows exactly that many.
3. Editing a name inline saves on Enter, the row shows a tick, and a page reload shows the new value.
4. With JS disabled the same edit works via a normal form POST and redirect.
5. Entering an invalid stage returns 422 and the cell keeps its old value.
6. CSV import shows the dry-run diff and writes nothing until "Apply" is pressed; a second import of the same
   file reports `0 new, 0 updated, 1 duplicate`.
7. `/nonprofits` pages through all 6,417 rows; the 224 Oregon rows are reachable via `?state=OR`.
8. Deleting a person who has send records shows those records in the confirm page and deletes only the person
   (the `outreach` rows survive, orphaned by design — say so on the page).
9. Empty database renders the empty state, not a crash.
10. `pytest -q` passes; `ruff check app` clean.

## 8 · Verification

```bash
python3 -m pytest tests/test_rosters.py -q
curl -s 'http://127.0.0.1:8100/volunteers?stage=Assigned' | grep -c '<tr'    # filtered rows only
curl -s 'http://127.0.0.1:8100/nonprofits?state=OR' | grep -c '<tr'          # ≤ 100 + header
curl -s -X POST http://127.0.0.1:8100/volunteers/000000000000000000000000/field \
     -d 'field=stage' -d 'value=NotAStage' -o /dev/null -w '%{http_code}\n'   # 422
```

## 9 · Done means

268 people and 6,417 organizations are visible, searchable, correctable and importable — and no one has to open
`mongosh` or a spreadsheet to fix a typo.
