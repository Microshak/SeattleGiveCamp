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

## Execution notes

Executed 2026-12-09. The live `sgc` cluster was read-only throughout: every check against it was a
GET, plus the §8 invalid-value POST, which validates before it touches Mongo and returns 422. No
insert, update, delete, upsert, collection creation, schema apply or CSV Apply was run against it.
Write paths (inline edit, CSV Apply, delete) are covered offline by the fixture stores in
`tests/conftest.py` and by the stub-collection tests in `tests/test_rosters.py`.

### What was added

- `app/routes/volunteers.py` (real screen), `app/routes/nonprofits.py` (roster + notes).
- `app/rosters.py` (field validation, CSV mapping/diff, paging/URL helpers, small markdown renderer)
  and `app/roster_stores.py` (the Mongo-backed stores the routes depend on).
- `app/templates/volunteers/roster.html`, `app/templates/nonprofits/roster.html`,
  `app/templates/nonprofits/notes.html`, `app/templates/partials/cell.html`,
  `app/templates/partials/pager.html`, shared `app/templates/import.html` and
  `app/templates/delete.html`, and `app/templates/errors/roster.html`.
- `app/static/console.js` (the project's first JavaScript, roster cells only) and a 522-byte
  functional extension at the end of `app/static/console.css` (`.th-sort`, `.pager`, `.cell-tick`).
  The bytes before the extension remain identical to `redesign/assets/console.css`; the design
  original was not touched.
- Additive repository helpers in `sgc/repo/people.py`, `organizations.py`, `outreach.py` and
  `campaigns.py`. No collection, field, validator or index was added, and `schema apply` was not run.
  `sgc/schema.py` explicitly allows repository helpers; the existing functions were left intact.
- `tests/test_rosters.py`; `tests/test_app_shell.py` updated for the two new nav links and the real
  roster; `tests/conftest.py` gained offline roster fakes and a guarded live-database policy. The
  default skips the destructive fixtures against a remote cluster; `SGC_TEST_DB_REMOTE=1` opts in;
  localhost always runs; and `test_db` refuses to `drop_all`/`apply` unless the resolved database is
  exactly `sgc_test`. `tests/test_live_guard.py` proves that policy. This is what lets a plain
  `pytest -q` pass without ever writing to the Atlas cluster while keeping the remote run opt-in.
- `tests/fixtures/roster_people.csv`, `roster_organizations.csv`, `import_volunteers.csv`,
  `import_volunteers_split.csv` and `import_nonprofits.csv` — clearly fake test data only. A scoped
  `!tests/fixtures/*.csv` exception was added to `.gitignore` (which otherwise ignores every CSV)
  so these fixtures are tracked; no production export was copied into the repo.

### Decisions and deviations

1. **Volunteer Stage is `people.roles`.** `sgc/enums.py` has no separate volunteer-stage enum and
   the live `people.attributes` objects are empty. The cell validates against `PEOPLE_ROLES`
   (`volunteer`, `alumni`, `sponsor_contact`, `venue_contact`, `student_club_contact`), so "128
   volunteers" is `?stage=volunteer` and "268 alumni" is `?stage=alumni`. The mockup's
   Invited/Registered/Assigned sample labels are not in the data model and were not invented.
   Editing the Stage cell replaces `roles`; importing a stage adds the role without dropping any
   role the person already has. Display prefers `volunteer`, then `alumni`, then the first role.
2. **First year is stored in `attributes.first_year`.** No schema field exists for it; `attributes`
   is the schema's free-form object, so no schema change or `schema apply` was needed. It is blank
   for all 268 live people today and the filter list is populated from distinct stored values.
3. **Nonprofit Stage is read-only and renders "—".** `PIPELINE_STAGES["nonprofit"]` is empty, exactly
   as the mockup's warning says. Editing it would invent a stage vocabulary the schema does not own.
4. **The Lists column, Last-contact column and bulk-action bar are not built.** Lists/segmentation is
   PRD 44 and bulk actions depend on it; the PRD's column list for this screen omits them. The
   checkbox column was therefore omitted too. The mockup's Columns, Board view and Export buttons
   and its two explanatory cards at the foot of the volunteer page are likewise outside the PRD's
   scope and are not rendered. Header counts are links and the pager links preserve every filter.
5. **Import is three surfaces:** `GET /volunteers/import` (upload form), `POST /volunteers/import`
   (column map + dry-run diff; reads only) and `POST /volunteers/import/apply` (writes). The same for
   `/nonprofits`. Apply is disabled when the diff is all duplicates. A second import of the same file
   reports `0 new, 0 updated, 1 duplicate`.
6. **Delete confirmation** is `GET /volunteers/{id}/delete` (or `/nonprofits/{id}/delete`); the page
   lists campaigns that target the record and the first 20 outreach rows. The write is
   `DELETE /volunteers/{id}` and a POST alias `/volunteers/{id}/delete` for the no-JavaScript form.
   The ledger is never touched; the page says the rows are orphaned by design.
7. **The cell endpoint returns a `<td>` for PATCH and for POST with `X-Roster-Cell: 1`.** A plain
   browser form POST (no JavaScript) redirects 303 with `?saved=<field>`. This is how both the
   "returns the rendered `<td>`" and "with JS disabled … redirect" criteria hold. Invalid values
   are rejected before the row lookup, so the §8 empty-id request still returns 422.
8. **The markdown notes page is not seeded.** `settings` has no `nonprofit_notes` key on the live
   cluster, so `/nonprofits/notes` shows an honest empty state until Mike saves text. The preview is
   a small escaped Markdown subset (headings, paragraphs, lists, blockquote, inline code/bold/
   italic/links) because the repo has no markdown package and the brief forbids adding one. The
   mockup's "History", "autosave" and static to-do card are not implemented; "History" is disabled
   with the same "Not in this prototype" treatment as the facts screen. The Sources card counts are
   read from the database, not copied from the mockup.
9. **The mockup's "Replies recorded 0" stat is not a link** because `outreach` has no replied rows
   and there is no inbound-reply screen; every other stat is a link to its filtered view.
10. **The CSS is extended, not edited.** The added rules are functional (sortable header links,
    pager bar, saved tick). The design palette and existing rules are untouched.
11. **PRD 42 introduces the project's first JavaScript** (`app/static/console.js`, one self-hosted
    `defer` tag, no inline script, no CDN), so PRD 40 §7.5's literal "no `<script>`" now reads
    "exactly one local script"; `tests/test_app_shell.py` was updated to assert exactly that.

### Live-data discrepancies (reported, not faked)

- `organizations` kind `nonprofit` is **6,417**, matching the PRD. **6,413 have an email**, matching.
- State is **6,217 WA / 20 OR**, not the PRD's 6,193 / 224. A further 180 nonprofit rows carry other
  states (CA, DC, TX, …), so `?state=OR` reaches all 20 Oregon rows but not 224. The live
  `address.state` was built from the IRS **entity** address; mailing/legal addresses live under
  `attributes.addresses` and can differ. No data was changed to make 224 true.
- There are **3,613 nonprofit sends** (`outreach`, campaign `nonprofits-2026`), matching the PRD's
  send count, but **3,642 organizations** have an address that appears in those sends: 29 of the
  3,613 recipient addresses are shared by more than one organization. The roster therefore shows
  Contacted 3,642 / Not yet contacted 2,775 (PRD: 3,613 / 2,804). All three numbers are computed from
  the live collections; the stat detail states the 3,613 send count.
- `people` is 268, with 128 carrying `roles: volunteer` and 268 carrying `roles: alumni`, matching.
  `attributes` is empty on every live person, so First year is blank until edited.
- Every `outreach` row has `at: null`, `org_id: null` and `person_id: null`; the delete confirm joins
  by recipient email and falls back to `created_at` for the displayed date. A future PRD that wants
  id-linked history will have to backfill or accept the same join.
- `settings` currently holds only `event`, `filters` and `utm`; there is no `nonprofit_notes` row.

### What the next PRD will trip over

- `attributes.first_year` is now the de facto volunteer first-year field. A later schema change that
  adds a real `first_year` must migrate it, and `PeopleStore` is the only writer today.
- Stage is a *view* over `roles`, not a scalar column. Code that wants a single volunteer stage must
  repeat the `volunteer` → `alumni` → first-role priority rule (or move it into the repository).
- The roster writes `name.full` only. A person whose `name` object later gains `first`/`last` will
  lose those keys when a name cell is edited, because the update replaces the name object.
- `people` and `organizations` rows are joined to `outreach` by email because every `person_id` and
  `org_id` is null. Shared addresses mean a "contacted" count can exceed the send count; decide
  whether that is desired before PRD 44 builds segments on it.
- Nonprofit stage stays empty until `PIPELINE_STAGES["nonprofit"]` is filled in `sgc/enums.py` and
  the validator is re-applied. The roster deliberately has no writer for it yet.
- The import does not create a `runs` row, and the delete confirm shows at most 20 sends. If audit
  history or a full send list is needed, that is the place to add it.
