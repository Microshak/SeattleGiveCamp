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
