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
