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
