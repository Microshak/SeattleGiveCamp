# PRD 41 · Facts — one source of truth for the event

| Status | Version | Depends on | Size |
|---|---|---|---|
| Ready | 1.0 | PRD 40 useful, not required (read `00-BRIEF.md` first) | ~half day |

**Goal.** A single `facts.yaml` at the repo root holding every fact about the event (dates, venue, EIN, tiers,
links, contact addresses), plus a loader, a publisher and template renderers — so that changing the venue is
one edit in one file and stale copy becomes impossible.

---

## 2 · Context you need

- Today these facts live in: `GMailer/.env.*` (event title in subjects), email HTML in `GMailer/email/*.html`
  (hardcoded dates), `Notes.md` (EIN, addresses), and people's heads. The systems review found hardcoded
  dates in templates as a recurring failure.
- The mockup `redesign/facts.html` is this screen: a form per fact with a "used by" column showing which
  templates read it, and a `dist/facts.json` publish block.
- Rule 5 of the BRIEF: never hardcode a date or venue anywhere else. This PRD creates the alternative.
- EIN is **47-2723225**; the event is a 501(c)(3) weekend; the 2026 weekend ran in October; the next one is
  **2027-10-15 → 2027-10-17** (tentative, and that uncertainty is the point).

## 3 · In scope

- `facts.yaml` at repo root with this shape:

```yaml
event:
  name: Seattle GiveCamp
  year: 2027
  dates:            # null means "not announced" and renders as the placeholder
    start: null
    end: null
  venue: null       # {name, address, city, state, zip} or null
  format: in-person
org:
  legal_name: Seattle GiveCamp
  ein: 47-2723225
  status: 501(c)(3)
  address: {line1: "", city: "", state: WA, zip: ""}
  founded: 2009
links:
  site: https://seattlegivecamp.org
  donate: https://givebutter.com/WlAKai
  apply: ""
  volunteer_signup: ""
contact:
  email: michael@seattlegivecamp.org
  phone: null
tiers:            # sponsor tiers and what each gets
  - {name: Platinum, amount: 5000}
  - {name: Gold, amount: 2500}
  - {name: Silver, amount: 1000}
```

- `sgc/facts.py` — `load_facts(path=None)`, cached per process, validated with pydantic. Raises
  `FactsError` with a readable message on a missing key, not a traceback.
- Renderers used by templates: `venue_line`, `event_dates`, `event_year`, `donate_url`, `unsubscribe_line`,
  `ein`. Each returns a string or the documented placeholder — **never** `None` rendered as "None".
- `GET /settings/facts` — the screen from `redesign/facts.html`: grouped fields, "used by" list per fact,
  save button (POST), and the publish block showing `dist/facts.json` + the rsync line.
- `POST /settings/facts` — writes `facts.yaml` atomically (temp file + `os.replace`), revalidates, redirects
  with a flash message.
- `dist/facts.json` publisher — `python -m sgc.cli facts publish` writes the JSON the WordPress theme reads.
- `tests/test_facts.py` — loader defaults, placeholder behaviour, atomic write, publish output.

## 4 · Out of scope

Editing `facts.yaml` from the CLI, versioning/history of changes, any WordPress write. The console never
publishes to the site; it writes `dist/facts.json` and the site pulls it.

## 5 · Data

No new collection. `facts.yaml` is a file, not a document — it must be greppable and diffable in git. The
`settings` collection is **not** used for this.

## 6 · Build

1. `facts.yaml` with the shape above, every uncertain value `null`.
2. `sgc/facts.py` + `tests/test_facts.py`.
3. `sgc/cli.py` — add a `facts` subcommand with `show` and `publish`.
4. `app/routes/settings.py` — `GET/POST /settings/facts`.
5. `app/templates/settings/facts.html` — port `redesign/facts.html`.
6. `app/templating.py` — register the renderers as Jinja globals so templates call `{{ venue_line }}`.

## 7 · Acceptance criteria

1. `facts.yaml` is the only place the event year, dates, venue, EIN or donate URL appear in the repo
   (`grep -rn "47-2723225" --include=*.py --include=*.html app/ sgc/ | grep -v tests` → no hits).
2. With `venue: null`, `{{ venue_line }}` renders exactly `venue announced soon` — and the phrase appears in
   the email preview on the template screen.
3. With `dates.start: null`, `{{ event_dates }}` renders `dates announced soon`.
4. Setting a venue in the UI and saving changes every template preview on the next request, with no code edit.
5. A malformed `facts.yaml` produces a styled error page naming the key, not a 500 traceback.
6. The save is atomic: killing the process mid-write cannot leave a truncated `facts.yaml` (test writes to a
   temp dir and asserts the original survives a simulated failure).
7. `python -m sgc.cli facts publish` writes `dist/facts.json` with the same values, valid JSON.
8. The Facts screen lists, for each field, which templates read it.

## 8 · Verification

```bash
python3 -m pytest tests/test_facts.py -q
python3 -m sgc.cli facts show
python3 -m sgc.cli facts publish && cat dist/facts.json | head
grep -rn "47-2723225" app/ sgc/ --include=*.py --include=*.html | grep -v tests || echo "EIN appears nowhere in code"
```

## 9 · Done means

Changing the venue is one field on one screen, and every email, every page and every grant form updates —
with no way to leave a stale date behind.
