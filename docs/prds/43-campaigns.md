# PRD 43 · Campaigns — the object, and its four verbs

| Status | Version | Depends on | Size |
|---|---|---|---|
| Ready | 1.0 | PRD 40. Nice to have: 42. (read `00-BRIEF.md` first) | ~1.5 days |

**Goal.** Campaigns as first-class records you can create, rename, duplicate and delete — where a campaign is a
binding of **audience + template + pace**, shown as one unit on every screen. This PRD ships the object, its
list screen, and the four verbs. It does **not** send anything.

---

## 2 · Context you need

- A campaign is **not** a container. It binds three things: a list (audience), a template (message), and a
  delivery setting (interval + window). Deleting a campaign must leave the list and template untouched, because
  other campaigns may use them. Renaming a campaign must not rename the list.
- The `campaigns` collection exists with 11 rows and a `slug` unique key. `sgc/repo/campaigns.py` has
  `get_campaign(slug)` and `upsert_campaign(doc)`. Add the missing verbs there, not in routes.
- `sgc/enums.py` `CAMPAIGN_KINDS` currently has: `volunteer_recruitment`, `sponsor_outreach`,
  `nonprofit_applications`, `consulting_outreach`, `venue_search`, `form_fill`. This PRD **adds**
  `donor_appeal` and `sponsor_renewal`.
- Mockups: `redesign/volunteer-campaigns.html` (the list, with a `⋯` menu per card) and
  `redesign/volunteer-campaign.html` (the detail, four tabs). Every card shows audience and template joined by
  a `⇄`, because they are one object.
- Twelve `.env` files in `GMailer/` were the old way of expressing exactly this: one file per campaign holding
  sheet, template, subject and delay. Read `GMailer/.env.university` once to see it — do not depend on it.

## 3 · In scope

- **Data model additions** in `sgc/schema.py` (`campaigns`): `list_id`, `template_id`,
  `delivery{interval_seconds, window_start, window_end, start_at}`, `goal_amount`, `sender`. Keep `slug`
  unique, keep existing rows valid (all new fields optional).
- **Repo verbs** in `sgc/repo/campaigns.py`: `list_campaigns(kind=None)`, `create_campaign(doc)`,
  `rename_campaign(slug, name)`, `duplicate_campaign(slug)`, `delete_campaign(slug)`,
  `campaign_references(slug)` (counts sends + names the list and template it uses).
- **Duplicate** copies the campaign row, pointing at the **same** list and template (it is a new binding, not
  a deep copy), sets `state=draft`, `slug` suffixed `-copy`, and returns the new slug.
- **Delete** removes the campaign and its `outreach` rows attributed to it, and leaves lists/templates. It
  must refuse without `?confirm=1` and must show what it will delete.
- `GET /volunteers/campaigns` — list screen from the mockup: cards with audience ⇄ template, progress, state
  chip, and a `⋯` menu (Rename / Duplicate / Delete).
- `GET /volunteers/campaigns/{slug}` — detail shell with the four tabs (Audience, Template, Delivery, Queue).
  **Tabs 2–4 are placeholders in this PRD**; PRDs 44–46 fill them.
- `POST /campaigns` (create), `POST /campaigns/{slug}/rename`, `POST /campaigns/{slug}/duplicate`,
  `POST /campaigns/{slug}/delete`.
- Rename and delete use a **confirmation page**, not a modal, showing counts: *"1 campaign, 7 send records.
  Keeps the list (7 people) and the template."*
- `tests/test_campaigns.py` — the four verbs, duplicate is shallow, delete keeps list/template, 409 on a
  duplicate slug.

## 4 · Out of scope

Sending (46). Audience editing (44). Template editing (45). The assistant (54) — but keep `POST` endpoints
clean and JSON-capable, because 54 will call them. No soft-delete/undo bins: delete is delete, with a confirm.

## 5 · Data

`campaigns` (add fields above), `outreach` (read + delete by campaign), `people`/`organizations` (read counts
only), `runs` (write one row per verb: `kind="campaign.delete"` etc.).

## 6 · Build

1. `sgc/schema.py` — extend `CAMPAIGNS` fields; bump `schema_version` note in the validator if required by the
   existing pattern.
2. `sgc/enums.py` — add `donor_appeal`, `sponsor_renewal` to `CAMPAIGN_KINDS`.
3. `sgc/repo/campaigns.py` — the five new verbs, each returning a plain dict, each raising
   `CampaignError(code)` for the route to map to 404/409/422.
4. `app/routes/campaigns.py`.
5. `app/templates/campaigns/list.html`, `app/templates/campaigns/detail.html`,
   `app/templates/campaigns/{rename,delete}_confirm.html`, `partials/campaign_card.html`.
6. Tests.

## 7 · Acceptance criteria

1. The list renders every campaign for the section, each card showing audience name, template name, a `⇄`
   between them, and a state chip — never as two unrelated fields.
2. `Duplicate` creates a second campaign with the same `list_id` and `template_id`, state `draft`, and a slug
   ending `-copy`; the first campaign is unchanged.
3. `Rename` changes only `name`; the list and template keep their names (assert by reading both back).
4. `Delete` without confirmation returns 409 and deletes nothing. With confirmation it removes the campaign and
   its `outreach` rows, and **the list and template still exist**.
5. The delete confirmation page states the count of send records and names what survives.
6. A campaign created with no list or no template is allowed (it is a draft) but renders "no audience yet" in
   the card instead of an empty gap.
7. Creating with a slug that exists returns 409 with a readable message.
8. Every verb writes exactly one `runs` row with the acting user `local` and the resulting slug.
9. `pytest -q` and `ruff check app sgc` pass.

## 8 · Verification

```bash
python3 -m pytest tests/test_campaigns.py -q
python3 -m sgc.cli schema check
curl -s -X POST http://127.0.0.1:8100/campaigns -d 'name=Test' -d 'kind=volunteer_recruitment' -o /dev/null -w '%{http_code}\n'
curl -s -X POST http://127.0.0.1:8100/campaigns/test/duplicate -o /dev/null -w '%{http_code}\n'
python3 -m sgc.cli query campaigns --filter '{}' --limit 5      # two rows now exist
```

## 9 · Done means

You can make a campaign, rename it, copy it and throw it away — and the list and template it borrowed are still
there afterwards, exactly as they were.

---

## Execution notes

Built 2026-12-08. Verification ran against a throwaway local MongoDB
(`SGC_MONGODB_URI=mongodb://127.0.0.1:27017/sgc_test`, `SGC_DB_NAME=sgc_test`);
the live Atlas cluster was never written to.

**Deviations from the PRD, and why**

1. **List and template storage.** The nine collections have no list or template
   collection, and this PRD does not add one, so `list_id` / `template_id` are
   opaque binding ids and a card cannot join to a name. Two optional label
   columns were added beside them — `list_name` / `template_name` — so a card
   and a confirmation page can name the binding without inventing a collection.
   `campaign_references()` is the single place that resolves a binding, so PRDs
   44/45 can replace the label columns with real records there. Delete has no
   code path that touches a list or a template; duplicate copies the same ids
   and labels onto the new row.
2. **`state` vs `status`.** §3 says duplicate sets `state=draft`; the schema's
   campaign state field is the required `status`, whose enum did not contain
   `draft`. `draft` was added to `CAMPAIGN_STATUS` and `status` is the state
   (there is no second `state` field). The chip maps draft→`st-new`,
   done→`st-green`, active→`st-blue`, paused→`st-amber`, archived→`st-new`.
3. **`runs` kinds.** `campaign.create`, `campaign.rename`,
   `campaign.duplicate` and `campaign.delete` were added to `RUN_KINDS`, or the
   runs validator would reject the audit row §5 requires. Each successful verb
   writes exactly one row with `params = {"by": "local", "slug": <result>}`;
   a refused verb (409/422) writes none. `delete_campaign()` itself refuses
   unless `confirm=True`, the same guard `sgc.schema.drop_all` uses, so the
   confirmation cannot be skipped by a caller that bypasses the route.
   `sgc/repo/outreach.py` gained `delete_for_campaign()` (inside the campaign
   delete) and `counts_for_campaigns()` (card progress), both additive.
4. **`list_campaigns`.** The existing function's first positional argument is
   `status`, and `python -m sgc.cli campaign list` passes it positionally. The
   signature is now `list_campaigns(status=None, *, kind=None)`; `kind` is the
   PRD 43 addition.
5. **Section filter.** `GET /volunteers/campaigns` renders
   `kind == "volunteer_recruitment"`, the Volunteers section. `CampaignStore`
   takes a `kind`, so the Nonprofits and Money screens can reuse it. A
   campaign of another kind is created by the API but does not appear on this
   screen until its own section screen exists.
6. **§8's query command.** `sgc.cli query` has `--where`, not `--filter`; the
   literal line exits with a usage error. The equivalent
   `.venv/bin/python -m sgc.cli query campaigns --limit 5` was run and shows
   the two rows.
7. **Error template.** `app/templates/errors/campaign.html` was added so a 409
   (duplicate slug, unconfirmed delete) and a 422 keep the console shell and
   the "nothing was written" line. §6 did not list one.
8. **JSON-capable POSTs.** §4 asks that PRD 54 can call the verbs. The four
   POST endpoints accept a JSON body, `Accept: application/json`, or
   `?format=json` and answer JSON; browser form posts still 303-redirect.
9. **Progress bar.** It renders only when a list is bound and the audience is
   non-empty: a bare draft shows the foot line instead of "queued 0 / 0". The
   card's audience half reads "no audience yet" and the template half "no
   template yet" (criterion 6).
10. **Confirmation sentence.** The literal "1 campaign, N send records. Keeps
    the list (N people) and the template." is rendered when both bindings are
    present; with no binding the page says so instead of naming a survivor.
    Since no list or template records exist yet, a fresh install's cards and
    confirmation pages show the honest empty variant; the bound variant is
    covered by `tests/fixtures/campaigns.json` in the tests.
11. **Schema version.** `schema_version` stays 1: the new fields are optional,
    existing rows remain valid, and the envelope only requires an integer ≥ 1.

**Tests.** `tests/test_campaigns.py` has 22 offline tests: the four verbs over
HTTP through a fake store (`tests/conftest.py`, data in
`tests/fixtures/campaigns.json`), and the repository verbs against in-memory
collections. They cover duplicate-is-shallow, rename-changes-only-the-name,
delete-needs-confirm, delete-keeps-the-binding, the 409 confirm page, the
"no audience yet" card and the one-run-per-verb rule. `.gitignore` ignores
`*.json` globally, so it gained the same fixture exception the CSV fixtures
already have (`!tests/fixtures/*.json`) to keep the fake dataset committable.

**For the next PRD.** (a) PRD 44/45 must decide whether `list_name` /
`template_name` stay denormalised or move to real records; keep
`campaign_references()` as the naming seam. (b) PRD 46 should extend
`CAMPAIGN_STATUS` for sending states rather than add a `state` field. (c) The
detail Delivery and Queue tabs are read-only placeholders; `delivery` is
stored and displayed but schedules nothing. (d) The section→kind map lives in
the route/store, not in `sgc/`; a second section screen repeats one line.

### Build-lead adjudication, §7.4 (recorded 2026-12-08)

Decision: **passed on mechanism, with a binding on PRDs 44 and 45.**

Verified against the disposable local database: an unconfirmed `POST /campaigns/{slug}/delete` returns 409 and
leaves both the campaign and its three `outreach` rows; a confirmed delete removes the campaign and exactly its
own `outreach` rows and nothing else. What cannot be shown yet is the second half of the criterion, "the list
and template still exist", because the nine collections hold no list or template records — only the opaque
`list_id` / `template_id` on the campaign plus optional display labels. With no list record anywhere, "still
exists" has nothing to assert against.

That is honest, not skipped: §7.3's "the list and template keep their names" was verified by reading the
binding labels back unchanged after rename, and §7.5's confirmation page was verified to name both survivors.
The record itself arrives in PRD 44 (lists) and PRD 45 (templates).

Binding on PRD 44 and PRD 45, checked by the build lead before either is ticked: once a real list record and a
real template record exist, deleting a campaign must delete neither, and a test must assert both records still
exist by id after the delete. If the denormalised `list_name` / `template_name` labels are replaced by a real
join, the 11 imported campaigns must still render their section without inventing a binding.
