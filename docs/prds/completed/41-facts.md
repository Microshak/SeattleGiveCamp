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

## Execution notes

Executed 2026-12-08 against the PRD 40 shell. No new dependency, no schema or collection change.

- `facts.yaml` matches §3: dates and venue are `null`, the year is 2027, and the EIN/links are the
  only real values.
- `sgc/facts.py` uses PyYAML 6.0.3, already present in `.venv`; `requirements.txt` is unchanged and
  no package was added. YAML is the file format the PRD specifies.
- `sgc/facts.py` validates with pydantic (`extra="forbid"`), caches on the file's
  `(mtime_ns, size, inode)`, and `write_facts()` serialises, re-validates the exact text that will
  land on disk, writes a temp file beside the target, `fsync`s it and calls `os.replace`.
- Jinja would print a bare function object for the design's `{{ venue_line }}`, so
  `app/templating.py` registers small callable wrappers: both `{{ venue_line }}` and
  `{{ venue_line() }}` return the string.
- Placeholders: `venue_line`, `event_dates` and `event_year` as documented. `donate_url` returns
  `""` when the link is empty so a caller can omit the button. `unsubscribe_line` is the plain line
  "Unsubscribe: reply to this email." because no public unsubscribe endpoint exists. `ein` is
  "EIN not set" when empty.
- Deliberate mockup deviations:
  - "Venue status" and "UTM campaign" have no key in §3's shape, so they are not on the form.
  - Tiers are editable rows instead of the mockup's "Edit tiers" button; adding/removing tiers is
    not built (this stack has no JS).
  - "Publish to WordPress" is not a button: §4 forbids any WordPress write. The publish card shows
    `dist/facts.json`, the CLI command and the rsync line.
  - "View diff" is a disabled button; diffing is out of scope.
  - The mockup's "Current spread" card is stale sample data. It is replaced by a truthful "Rendered
    right now" card using the same `.kv` markup, so the placeholders are visible.
  - Fields are grouped into stacked `.pane`s (Event, Organization, Links & contact, Tiers) instead
    of one pane; the existing `.pane` classes are reused.
  - "Used by" is a hint under every field plus the mockup's "What depends on this" card, not a
    third column; the mockup's form is full-width.
  - The pane hint says "repo root · the only copy" instead of the mockup's fake version/editor/time;
    change history is out of scope (§4).
- Criteria 2 and 4 name "the template screen". No template or preview screen exists in `app/`
  (PRD 40 shipped the roster only) and §6 does not add one, so the email-preview clause cannot be
  demonstrated here. The renderer side is verified: `{{ venue_line }}` renders exactly
  `venue announced soon`, and a venue saved through `POST /settings/facts` changes `{{ venue_line }}`
  on the next render with no code edit. The template-screen PRD should call these globals.
- The flash is the `?saved=1` query parameter on the 303 redirect; the PRD 40 shell has no session
  middleware and this PRD did not add one.
- `SGC_FACTS_PATH` is a test/tooling override for the facts file; normal runs use the repo-root
  `facts.yaml`. It is a path, not a secret.
- `tests/fixtures/facts.yaml` is fake data for the offline tests, per BRIEF rule 7.
- `dist/facts.json` is generated; `dist/` is already in `.gitignore`.

### Build-lead adjudication, §7.2 and §7.4 (recorded 2026-12-08)

Decision: **deferred to PRD 45, not waived.**

§7.2 and §7.4 each have two halves. The half this PRD owns is met and verified against the committed
tree: `{{ venue_line }}` renders exactly `venue announced soon`; `{{ event_dates }}` renders exactly
`dates announced soon`; a venue saved through `POST /settings/facts` changes the rendered value on the
next request with no code edit (`test_saving_a_venue_changes_every_renderer_next_request`).

The other half — "in the email preview on the template screen" and "every template preview" — refers to a
screen that no PRD before 45 builds. Building a preview here would break §3 ("In scope" lists no such
screen) and would pre-empt PRD 45, which owns the template screen and its live preview. The smallest
honest action is to leave the renderers in place and close the clause where the screen actually exists.

Binding on PRD 45, checked by the build lead before that PRD is ticked: the volunteer and nonprofit
template previews must call `{{ venue_line }}` and `{{ event_dates }}` (never a hardcoded venue or date),
the phrase `venue announced soon` must be visible in the preview while `facts.yaml` has `venue: null`, and
saving a venue on `/settings/facts` must change the preview on the next request.


**Closed by PRD 45 (2026-12-08).** The template screen now exists at the campaign Template tab, and both clauses
deferred above are verified against the committed tree: the preview body renders `venue announced soon` while
`facts.yaml` has `venue: null`, the console preview line names the real recipient from the campaign audience, and
`test_saving_a_venue_changes_the_next_preview_with_no_code_edit` proves that saving a venue on `/settings/facts`
changes the next preview with no code edit. The previews call the registered `venue_line` / `event_dates` globals
and hardcode neither.
