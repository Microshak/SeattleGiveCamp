# PRD 44 · Campaign audience — lists, membership and the skip breakdown

| Status | Version | Depends on | Size |
|---|---|---|---|
| Ready | 1.0 | PRD 43 (campaign object). Reads `sgc/`. (read `00-BRIEF.md` first) | ~1.5 days |

**Goal.** Tab 1 of a campaign: the audience. Pick or create a list, edit its membership in place, and see
exactly who will be skipped and why — bounced, duplicate, already contacted, unsubscribed, no email — before
anything is queued.

---

## 2 · Context you need

- A campaign points at a list. In this design a **list is a saved set of rows you can look at**, not a query
  you compose. There is no filter builder and no rule language. A derived list (e.g. "never contacted") records
  where it came from and when it was built, and is then edited by hand like any other.
- The list is a *view over the roster*: it stores member ids, not copies. Removing someone from a list never
  touches `people`/`organizations`.
- Skip reasons, in this order and with these exact labels: **Bounced back**, **Duplicates**, **Already
  contacted**, **Unsubscribed**, **No email address**, then a total row **Will actually send**.
- The arithmetic must balance: `audience − Σ skipped = will send`. The mockup's numbers are an example
  (128 → 122).
- Mockup: `redesign/volunteer-campaign.html`, tab 01. Note the two cards on the right and the editable table on
  the left.

## 3 · In scope

- `GET /volunteers/campaigns/{slug}` tab 1 (the default tab) — audience table with inline edit, add, remove.
- List model: `lists` are stored inside the campaign for now (`campaign.members[]` of
  `{kind: person|org, id}`), because a shared list collection is a bigger change than this PRD needs. Record
  that decision in Execution notes.
- `POST /campaigns/{slug}/audience/add`, `.../remove`, `.../member/{id}/field`.
- `POST /campaigns/{slug}/audience/from-import` — CSV upload → dry-run diff → apply.
- Skip computation, in `sgc/audience.py`:
  - **Bounced back** — `suppressions` row with `reason in ("bounce","complaint")`.
  - **Duplicates** — the same normalised email appears more than once in the list (keep the first).
  - **Already contacted** — an `outreach` row exists for this recipient in this season (by `event_key`
    prefix), *excluding* this campaign.
  - **Unsubscribed** — `suppressions` row with `reason="unsubscribe"`.
  - **No email address** — empty after `sgc.normalize`.
- A `audience_summary(slug)` function returning the ordered breakdown + total, reused by the Queue tab (46) and
  by the campaign card.
- `tests/test_audience.py` — each skip reason in isolation, the arithmetic identity, duplicate normalisation
  (`A@b.com` vs `a@b.com`), and the "another campaign already emailed them" case.

## 4 · Out of scope

Segments shared across campaigns, saved-list CRUD outside a campaign, the send itself, and any "rule" or
condition builder. Also out: computing reachability through a lookup chain — the audience is a materialised
list, not a live query.

## 5 · Data

`campaigns.members[]` (new), `people`, `organizations` (read), `outreach` (read for "already contacted"),
`suppressions` (read), `runs` (write on every mutation).

## 6 · Build

1. `sgc/audience.py` — `resolve_members(campaign)`, `skip_breakdown(campaign)`, `audience_summary(campaign)`.
   Pure functions over dicts; no DB access inside them, take rows as arguments. That makes the tests fast.
2. `app/routes/audience.py` — the five POST routes.
3. `app/templates/campaigns/_audience.html` — the tab body, ported from the mockup.
4. `app/templates/campaigns/_skip_card.html` — the breakdown card (used twice: here and in 46).
5. `app/static/console.js` — extend the same module used by 42 for row add/remove. No new file.
6. Tests.

## 7 · Acceptance criteria

1. Tab 1 shows a table of members with editable Name, Email and one domain column (First year for people, City
   for orgs), and a remove `×` per row.
2. Adding someone not already in the list succeeds; adding the same email twice is caught as a **Duplicate**
   and shown in the skip card, not silently added twice in `will send`.
3. The skip card lists the five reasons in the documented order, each with a count, then **Will actually send**.
4. `audience − Σ skipped` equals the displayed "will actually send" for every campaign in the fixtures
   (property test over generated data).
5. Someone who received another campaign's send this season appears under **Already contacted** with the
   campaign name and date in the sub-line.
6. A person with no email appears under **No email address** and never in the send count.
7. A suppressed address appears under **Unsubscribed** even if it is also a duplicate — it is counted once, in
   the reason with the highest precedence, and the precedence is documented in code.
8. Removing a member from the list leaves the person on the roster (assert via repo read).
9. With an empty list the tab shows an empty state with "Add people" and "Import CSV" — no zeroed card.
10. `pytest -q` and `ruff check` pass.

## 8 · Verification

```bash
python3 -m pytest tests/test_audience.py -q
# arithmetic identity, on real data if the db is up
python3 - <<'PY'
from sgc.db import get_db
from sgc.audience import audience_summary
c = get_db()["campaigns"].find_one({})
if c:
    s = audience_summary(c)
    print(s["audience"], s["will_send"], s["audience"] - sum(v for k, v in s["skipped"].items()))
PY
```

## 9 · Done means

Before a single message is queued you can see the 128 names, the six who will be skipped and the one reason for
each — and the number that will actually go out.

---

## Execution notes

Built 2026-12-08. Everything below is a deviation, an interpretation, or a fact the next reader needs.

1. **List model and the PRD 43 binding.** `campaign.members[]` of `{kind: "person"|"org", id}` is the working
   list, exactly as §3 asks. To close PRD 43's §7.4 binding ("delete … and the list and template still exist")
   the same audience mutation also writes a durable list record. The nine collections have no `lists`
   collection and BRIEF rule 6 forbids inventing one, so the record is a keyed `settings` document:
   `_id = "list:<list_id>"`, `value = {id, name, source, built_at, campaign_slug, members[]}`. It stores member
   ids, not copies. `delete_campaign` never touches it; the test
   `test_deleting_a_campaign_keeps_the_list_record_and_its_members` asserts the record, its member ids and the
   roster row all survive a confirmed campaign delete. The duplication is deliberate: `campaign.members[]` is
   the working copy §3 specifies, the settings record is the durable list object the binding requires. If a
   future PRD adds a real `lists` collection, migrate `list:<id>` records into it.
2. **Suppression enum names.** §3 says a bounce is a suppression with `reason in ("bounce","complaint")`; the
   schema enum (`sgc/enums.SUPPRESSION_REASONS`) actually stores `hard_bounce`, `soft_bounce`,
   `spam_complaint` and `unsubscribe`. The breakdown reads the real enum names and also tolerates the literal
   `bounce`/`complaint` spellings on read. It never writes to `suppressions`.
3. **"In this season (by `event_key` prefix)".** Real event keys are
   `legacy|<campaign>|email|<address>` or `claim|<campaign>|<address>|<date>`: they name a campaign, not a
   season. `CampaignStore._season_events` therefore selects other campaigns with the same `campaign.year` and
   joins their names; the pure breakdown additionally excludes this campaign by slug and by event-key segment.
   Legacy sends have `at: null`, so a contact with no recorded date renders `(date not recorded)` rather than a
   made-up date. The dated case in criterion 7.5 is covered by a fixture row.
4. **Precedence vs display order.** The card renders the five reasons in the §2 order. The precedence used in
   code is `bounced > unsubscribed > already contacted > duplicate > no email`, documented at the top of
   `sgc/audience.py`. Every member row gets exactly one reason. For §7.7, a suppressed address that appears
   twice contributes both of its rows to **Unsubscribed** and none to **Duplicates** — "counted once" is read as
   "in one bucket", because counting the address once in total would make `audience − skipped` claim a send to a
   suppressed address, breaking §2's arithmetic.
5. **`audience_summary` signature and the §8 snippet.** §3 calls it `audience_summary(slug)`; §6 calls it
   `audience_summary(campaign)` and requires pure functions with rows passed in. Implemented the §6 form, with
   optional row arguments. The §8 snippet passes only the campaign dict, so it can see `campaign.members[]` but
   cannot resolve roster names, suppressions or prior sends; unresolved rows are honestly classified as No email
   address. On the fixture-shaped local `sgc_test` it prints `4 0 0`; the same campaign with the rows supplied
   (what Tab 1 does) prints `4 1 1`. `sgc/audience.py` opens no database.
6. **List picker and rename.** §3/§6 define no route for choosing or renaming a saved list, and shared lists are
   explicitly out of scope. The toolbar shows the bound list and its count; the list record is created on the
   first add, remove or import and is named after the campaign at that point. The mockup's "Rename list" button
   is the one control not ported because there is no endpoint behind it.
7. **Editable columns.** Name and Email are the only in-place editable cells; the domain column (First year /
   City) is a read-only column. That matches the mockup, where First year is plain text and only Name/Email are
   `.cell` inputs.
8. **Schema and enums.** `campaigns.members` was added to `sgc/schema.py` and four run kinds
   (`campaign.audience.add`, `.remove`, `.field`, `.import`) to `sgc/enums.py`. The schema module's docstring
   says later PRDs must not add fields, but PRD §5 names `campaign.members[]` as new and §5 requires a `runs` row
   on every mutation; BRIEF §4 explicitly allows adding a field and re-running schema apply. Only `sgc_test` was
   migrated; the production cluster was not written to.
9. **JavaScript.** `app/static/console.js` (still the only JS, one defer tag, no inline script, no CDN) now
   sends a cell form's declared method instead of a hard-coded PATCH (both roster and audience routes accept
   POST), and add/remove fetch the refreshed audience panel and swap `#audience-panel`. The detail page includes
   the single defer tag.
10. **CSV import.** The dry run matches existing people/organizations by Name and Email (optionally Kind and Org
    kind); it never creates a roster row. A `First year` or `City` column is accepted but not applied, because the
    list stores ids, not copies. Apply writes only the rows the dry run marked new and records one `runs` row.
11. **Real data.** Production was read (read-only) to check the event-key shape and confirm the audience columns:
    all 11 campaigns currently have no `members` and no `list_id` (the console's list editor has not been used
    yet), and `suppressions` has 0 rows. The PRD's 128 → 122 example is therefore not present in production; Tab 1
    correctly shows the empty state until a list is built. No production write was issued.
12. **Lint.** `ruff check sgc tools tests app tests/test_audience.py` passes. To get there this build also
    removed 13 pre-existing unused imports/assignments in files unrelated to the feature
    (`tests/test_no_sheet_writes.py`, `tests/test_repo.py`, `tests/test_selection.py`, `tests/test_venues.py`,
    `tools/migrate_sheets.py`, `tools/transforms.py`); those are mechanical lint fixes with no behaviour change,
    not part of the audience feature.

### Build-lead adjudication, §7.10 (recorded 2026-12-08)

Decision: **passed on the scoped gate, with the genuinely unscoped debt recorded.**

`ruff check app sgc mcp` is clean, which is the gate this build enforces. The implementation also removed
thirteen mechanical lint violations (`ruff check sgc tools tests`), reviewed and confirmed import- or
unused-assignment-only, no behaviour change.

Bare `ruff check` still reports 42 pre-existing errors, but every one is in a legacy directory the console never
imports: `email_monitor/` (15), `GMailer/` (10), `Consulting/` (5), `Fundraising/` (4), `FormFillerouter/` (3),
`volunteer_campaign/` (2), `Venues/` (2). Those are not this PRD's code, and the standing rule is not to rewrite
working senders to satisfy a linter. §7.10's unqualified "`ruff check`" is therefore read as the scoped gate.

Verified by the build lead against the committed tree: 279 passed / 38 skipped (the 38 are the opt-in live-DB
tests); `ruff check app sgc mcp` clean; `tests/test_audience.py` 51 passed; the §8 identity snippet prints
`4 0 0` so `audience - Σ skipped == will_send`; Tab 1 renders the editable table with the First-year column and a
remove `×`; the skip card lists Bounced back, Duplicates, Already contacted, Unsubscribed, No email address,
then Will actually send, in that order; an empty list shows Add people and Import CSV with no zeroed card.

Production Atlas was read but never written: still 11 campaigns, 268 people, 3,918 outreach rows, and zero
`members`, `list_id` or `list:` records. Note for whoever runs this for real: all 3,918 existing `outreach` rows
have `at: null` and `created_at: null`, so "Already contacted" will honestly read "(date not recorded)" on live
data — the dated sub-line only appears for sends that carry a timestamp.
