# PRD 51 · Sponsors — the pipeline and the benefits owed

| Status | Version | Depends on | Size |
|---|---|---|---|
| Ready | 1.0 | PRD 40, 43 (campaign pattern), 41 (facts). (read `00-BRIEF.md` first) | ~1 day |

**Goal.** A sponsor pipeline where the thing that actually goes wrong is visible: you cash the cheque and then
forget the logo on the shirt. Every agreement carries its promised benefits, and the screen shows which are
still owed.

---

## 2 · Context you need

- `organizations` holds `kind: sponsor_prospect` rows. Sponsor tiers are in `facts.yaml` (`tiers`): Platinum
  5,000 / Gold 2,500 / Silver 1,000 by default — amounts are configurable, never hardcode them in code.
- The failure this screen exists to prevent: a benefit promised in a signed agreement but never delivered
  (logo on the shirt, a booth, a social post, a website mention). It is a fulfilment checklist, not a CRM.
- Sponsor outreach is a campaign like any other (PRD 43's object with `kind="sponsor_outreach"`), so the email
  side is already covered — this PRD adds agreements and fulfilment.
- Mockup: `redesign/sponsors.html` — a pipeline board on the left, agreements + benefits on the right.

## 3 · In scope

- New collection `sponsorship_agreements` in `sgc/schema.py`:
  `org_id, tier, amount, signed_on, invoice_status, payment_status, benefits[]`,
  where each benefit is `{key, label, promised_by, delivered_at, evidence}`. Keys:
  `logo_shirt, logo_site, social_post, booth, email_mention, program_ad, other`.
- `GET /money/sponsors` — board of sponsors by stage (`prospect → contacted → negotiating → signed → paid →
  fulfilled`), plus a right pane per selected sponsor with its agreement and benefit checklist.
- `POST /money/sponsors/{org_id}/stage` — move through stages.
- `POST /agreements/{id}/benefit/{key}` — mark a benefit delivered, with an evidence field (URL or file name).
  `DELETE` the same to undo.
- **Owed benefits roll-up**: a count on the Money nav item and a banner on the sponsors screen — "3 benefits owed
  from 2 signed sponsors" — so it is impossible to forget between signing and the event.
- `GET /money/sponsors.csv` — what the shirt printer needs: sponsor name, tier, logo on file y/n.
- `tests/test_sponsors.py` — stage transitions, benefit toggling, owed roll-up maths, tier amounts read from
  facts.

## 4 · Out of scope

Invoicing, payment processing, contract documents, e-signature. Record `payment_status`; do not reconcile money
— the books are elsewhere.

## 5 · Data

New `sponsorship_agreements`; `organizations` (read/update stage); `facts.yaml.tiers` (read).

## 6 · Build

1. `sgc/schema.py` — agreement spec + indexes (`org_id`, unique).
2. `sgc/enums.py` — `SPONSOR_STAGES`, `BENEFIT_KEYS`.
3. `sgc/repo/sponsors.py`.
4. `app/routes/sponsors.py`.
5. `app/templates/sponsors/board.html`, `partials/sponsor_card.html`, `partials/benefits.html`.
6. Tests.

## 7 · Acceptance criteria

1. The board shows every sponsor organization grouped by stage, with counts per column.
2. Selecting a sponsor shows its agreement amount, tier and the benefit checklist with ticked/unticked state.
3. Marking a benefit delivered stores a timestamp and the evidence text, and the owed count decreases by one.
4. The owed roll-up appears in the Money nav badge and matches the sum of undelivered promised benefits from
   signed agreements — asserted in a test.
5. Tier amounts come from `facts.yaml`; changing Platinum to 6,000 in facts changes the displayed amount with no
   code change.
6. A sponsor with no agreement shows "no agreement yet" and cannot mark benefits (the control is disabled with
   the reason).
7. Stage transitions are validated; an illegal move returns 409 with the legal next stages.
8. `sponsors.csv` lists name, tier, amount, logo-on-file and prints in one page.
9. `pytest -q` and `ruff check` pass.

## 8 · Verification

```bash
python3 -m pytest tests/test_sponsors.py -q
curl -s http://127.0.0.1:8100/money/sponsors | grep -i 'benefits owed'
curl -s http://127.0.0.1:8100/money/sponsors.csv | head -3
```

## 9 · Done means

No sponsor ever pays and then waits for a logo on a shirt that nobody ordered — because the screen counts what
is owed until someone ticks it off.

## Execution notes

Built 2026-12-09. Verification on the finished tree: `.venv/bin/python -m pytest tests/test_sponsors.py -q` →
`26 passed, 1 skipped` (the live repository test; `27 passed` against the disposable local MongoDB); full
`.venv/bin/python -m pytest -q` → `521 passed, 40 skipped`; `ruff check app sgc mcp` and
`ruff check sgc tools tests` → clean. The screen, CSV, stage move, benefit tick and undo were exercised against
`mongodb://127.0.0.1:27017/sgc_test` only. The production Atlas cluster was never read or written.

### Design source and deliberate differences

- Layout, class names and copy are ported from `redesign/sponsors.html`: page head, four stat cards, the
  `.board`/`.col`/`.mini` board and the `.pane` detail with `.check` benefits and "Why benefits matter" card.
  The mockup's board is four sample columns; the PRD's six stages need `console.css` to add
  `.board.cols-6`/`.cols-7` with the same 1180/720/460px breakpoints as the base board.
- The mockup's right-hand "Renewal watch" card names Google, Amazon, Microsoft and Expedia as last year's
  sponsors. There is no renewal field and no last-year sponsor data in `sgc/`, so drawing it would invent data.
  It is replaced by the honest "How the number is counted" card. The mockup's Pipeline/Agreements/Benefits tabs
  are not rendered: only the pipeline screen is in scope, and the other two have no content model here.
- The mockup's "Sponsorship deck" and "+ Add prospect" are disabled buttons (out of scope). The PRD's CSV gets a
  real "Sponsor CSV" link in the page head. The board is above the detail pane, as in the mockup, rather than
  literally beside it as the §2 sentence describes; the HTML was treated as the specification.

### Interpretations that are not spelled out in the PRD

- **Stages and legacy rows.** `SPONSOR_STAGES` is exactly the six PRD stages. The 709 imported
  `sponsor_prospect` rows already carry `not_contacted`, `contacted`, `replied` and `declined`;
  `not_contacted` maps to `prospect`, `replied` to `negotiating`, and `declined` gets a seventh board column
  only when such rows exist. The four imported values remain legal in the validator so no imported row fails
  `schema apply`, and no sponsor disappears from the board.
- **Transitions.** A move advances exactly one stage along the PRD's arrow; the same stage is a no-op;
  `fulfilled` and `declined` are terminal. An illegal move returns 409 with the legal next stages in both the
  JSON and rendered error response.
- **"Signed" for the roll-up.** An agreement is live if its sponsor is at `signed`/`paid`/`fulfilled`, or the
  agreement carries `signed_on`. That is the set the banner, nav badge and stat cards count, so a signature
  cannot be lost just because the organization's stage has not caught up.
- **Undo and evidence.** Marking delivered requires evidence and stores `delivered_at` plus `evidence`. Undo is
  both the PRD's `DELETE /agreements/{id}/benefit/{key}` and a POST with `undo=1`, because the HTML checklist
  needs a form and the BRIEF says mutations are POST. Both write a `sponsor.benefit` run row.
- **Logo on file.** The agreement schema has no separate logo asset field, so `logo_on_file` means the
  `logo_shirt` benefit is ticked and carries evidence. That is the only stored fact that can answer the shirt
  printer honestly; the CSV never guesses.
- **Tier amount.** `facts.yaml` is read on every request. The facts amount is the displayed tier amount and the
  CSV amount. The agreement's own stored `amount` is shown as a separate line only when it differs, rather than
  silently overriding facts. A tier missing from facts renders "not in facts.yaml" instead of $0.
- **Nav badge.** The badge is the count from the last board load in this process, following the existing
  Integrations badge pattern: a fresh process does not invent a number, and every stage/benefit write redirects
  back to the board, which refreshes it. A failed database read no longer overwrites the last honest count with
  zero, and the green "0 benefits owed" banner is suppressed on that error.
- **No agreement form.** The Build list and §7 do not ask for a create-agreement screen, and §7.6 explicitly
  covers a sponsor without one. `create_agreement` exists in `sgc/repo/sponsors.py` for a seed/test/future write
  path; this screen displays and fulfils agreements and explains why the checklist is disabled when none exists.

### Surface changes beyond the Build list

- `sponsorship_agreements` is the eleventh collection, with a unique `org_id` index
  (`ix_sponsor_agreement_org`). `app/routes/data.py`, `tests/test_backup.py` and `tests/test_schema.py` were
  updated deliberately for 11 collections / 34 indexes; the Data screen's collection count is an exact string,
  so a later collection must update it again.
- `RUN_KINDS` gained `sponsor.stage` and `sponsor.benefit`; `sgc/cli.py` knows the new collection's natural key;
  the sidebar badge gained an optional `badge_tone` (Sponsors uses the existing `count warn` style).
- `app/sponsor_stores.py` is not named in the Build list. It holds the view models and the
  `SponsorStore`/in-memory-fake seam so the route and templates share one definition of the roll-up, tier and
  CSV rules. It sends nothing and touches no network.
- The fixture rows in `tests/test_sponsors.py` are invented and labelled; no production row or secret was
  copied. Demo rows used for the local curl check existed only in the disposable `sgc_test` database and were
  never written to a file or the production cluster.

### Left for the next PRD

- There is no UI or route to create or edit an agreement, a tier, a signing date, `invoice_status` or
  `payment_status`; the fields display and are records, not reconciliation. A later PRD that adds contracting
  must also decide how `amount` and `tier` stay in step with `facts.yaml`.
- The board renders every sponsor in one page. That satisfies §7.1 for the 709 live rows but will be a long
  page; search, a stage filter or paging is future work.
- `signed`, `paid`, `fulfilled` are the only stages that owe benefits. The imported `declined` column is a
  seventh column and legacy stage values stay legal; a future pipeline PRD that changes the stage vocabulary
  must update `stage_of` and the legacy map together.
- The nav badge is process-local until the board has been read. If a later PRD needs it on every screen, it
  needs a cheap global query or a persisted count, not the current last-load cache.
- `logo_on_file` is evidence-on-the-logo_shirt-benefit by construction. If a later PRD adds a dedicated logo
  asset field, the CSV rule should move to that field.
