# PRD 45 · Campaign template — edit the email inside the campaign

| Status | Version | Depends on | Size |
|---|---|---|---|
| Ready | 1.0 | PRD 43. PRD 41 for `facts` renderers. (read `00-BRIEF.md` first) | ~1 day |

**Goal.** Tab 2 of a campaign: choose the template, edit its HTML and subject **in place**, preview it rendered
with real merge data, and see checks that catch the mistakes that cost money — a stale venue, a missing
unsubscribe link, an unmerged field.

---

## 2 · Context you need

- Templates are HTML files today (`GMailer/email/*.html`, 10 of them) with `{{field}}` placeholders. They stay
  files on disk in `GMailer/email/` so the existing sender can use them; this PRD adds an editor, not a new
  template store.
- Merge fields available: `{{first_name}}`, `{{org_name}}`, `{{event_dates}}`, `{{venue_line}}`,
  `{{signup_link}}`, `{{donate_link}}`, `{{ask_amount}}`, `{{unsubscribe_url}}`. Unknown fields must be
  flagged, not silently empty.
- Two of those come from `facts.yaml` (PRD 41) and must never be typed literally into a template: dates and
  venue. The mockup shows the venue resolving to **"venue announced soon"** and that being correct.
- The editor must be a real `<textarea>` (a `<pre>` reads as read-only and was a bug found in review).
- Mockup: `redesign/volunteer-campaign.html` tab 02, and the standalone `redesign/volunteer-template.html`.

## 3 · In scope

- `GET /volunteers/campaigns/{slug}` tab 2 — subject input, template picker, HTML editor, live preview pane,
  checks list.
- `POST /campaigns/{slug}/template` — set which template the campaign uses (writes `template_id`).
- `POST /templates/{name}/save` — write the HTML back to `GMailer/email/{name}.html` atomically, with the
  previous version copied to `GMailer/email/.bak/{name}-{timestamp}.html` first.
- `POST /templates/{name}/duplicate` — copy to `{name}-copy.html` so editing a shared template never surprises
  another campaign. The UI offers this whenever a template is used by more than one campaign.
- `GET /templates/{name}/preview?campaign={slug}` — renders the template with the **first real recipient** from
  the campaign's audience, plus `facts` values. Returns HTML for the preview iframe.
- Checks engine, `sgc/template_checks.py`, returning a list of `{level: ok|warn|error, message}`:
  1. uses `{{venue_line}}` rather than a typed address — error if a street address is hardcoded
  2. uses `{{event_dates}}` — error if a 4-digit year or month name appears as literal text
  3. contains `{{unsubscribe_url}}` — error if missing
  4. every `{{field}}` is known — error listing unknown ones
  5. a plain-text alternative exists — warn
  6. tax-deductibility / EIN line present when the template asks for money — warn
- `tests/test_template_checks.py` + `tests/test_templates.py`.

## 4 · Out of scope

Drag-drop email builders, block editors, MJML, image uploads, sending a test email (that is 46 + the mailer).
Do not move templates into Mongo — files are diffable and the sender already reads them.

## 5 · Data

`campaigns.template_id` (write), `GMailer/email/*.html` (read/write on disk), `facts.yaml` (read).

## 6 · Build

1. `sgc/template_checks.py` — pure functions over `(html, subject)`.
2. `sgc/templates_store.py` — `list_templates()`, `read(name)`, `write(name, html)` with the `.bak` copy and
   atomic replace; path-safe (reject `../`).
3. `app/routes/templates.py` (save, duplicate, preview).
4. `app/templates/campaigns/_template.html` — the tab, ported from the mockup.
5. `app/static/preview.js` — debounce 400ms, POST the editor contents, swap the iframe `srcdoc`. The only new
   JS; keep it under 30 lines.
6. Tests.

## 7 · Acceptance criteria

1. The HTML editor is a `<textarea>` and accepts typing; the preview updates within 400ms of you stopping.
2. The preview renders with a real recipient from the campaign's audience (their first name appears) and with
   `facts` values — the venue shows `venue announced soon` while `facts.yaml` has `venue: null`.
3. Replacing `{{venue_line}}` with a literal address flips the check to **error** with the message naming the
   line.
4. Removing `{{unsubscribe_url}}` produces an error check; saving is still allowed but the campaign cannot be
   approved (state machine refuses later, in 46).
5. An unknown field like `{{frist_name}}` is flagged as an error and listed by name.
6. Saving writes the file and leaves a timestamped copy in `.bak/`; saving twice leaves two copies.
7. Editing a template used by two campaigns offers "duplicate first", and duplicating does not change the other
   campaign's `template_id`.
8. A template name containing `../` returns 400 and touches nothing.
9. `pytest -q` and `ruff check` pass.

## 8 · Verification

```bash
python3 -m pytest tests/test_template_checks.py tests/test_templates.py -q
curl -s 'http://127.0.0.1:8100/templates/university.html/preview' | grep -i 'venue announced soon'
ls GMailer/email/.bak | tail -3
```

## 9 · Done means

You can change a subject line or a paragraph from inside the campaign, see it rendered as the recipient will
see it, and the screen tells you when the copy has drifted from the facts.

---

## Execution notes

Built as specified, except where the repository disagreed with the PRD. The six checks live in
`sgc/template_checks.py` (pure, ordered exactly as §3 lists them); the file store is
`sgc/templates_store.py` (`list_templates`, `read`, `read_plain_text`, `write` with a timestamped `.bak` copy and
atomic replace, `duplicate`, path-safe names); the HTTP surface is `app/routes/templates.py`. Tab 2 is
`app/templates/campaigns/_template.html`, ported from `redesign/volunteer-campaign.html` (02 MESSAGE) and the
standalone `redesign/volunteer-template.html`: the template picker and subject are the `.tplbar`, the editor is a
real `<textarea class="editor">`, the preview is an iframe, and the checks are the `.lint` list under it. Saving
twice leaves two backups; a template shared by two campaigns shows `Used by 2 campaigns` and `Duplicate first`.

### Deviations, and why

1. **No `app/static/preview.js`.** The standing rule is that `app/static/console.js` is the project's only
   JavaScript, one defer tag, no inline script. The preview debounce was added there (`bindPreview`, 24 lines,
   `PREVIEW_MS = 250`) instead of creating a second file. §6.5 said "the only new JS"; this is the same code in
   the only JS file the console has. The 250 is deliberate: 400 spent the whole PRD budget waiting before the
   fetch started (measured 418ms end-to-end in round 1); 250 leaves the server round-trip inside the budget
   (measured 276ms and 274ms in round 2).
2. **The ten `GMailer/email/*.html` files contain no `{{field}}` placeholders.** §2 says they do; they do not, and
   `GMailer/send_org_emails.py` reads the file bytes and does no merge substitution. Editing those live templates
   would make the working sender send literal `{{venue_line}}` text, so no existing GMailer template was changed.
   The preview renders any template that *does* contain merge fields (proved by tests and by posting an edited
   body to `/templates/.../preview`), and every preview also carries a small, clearly labelled
   **Console preview** facts bar that names the resolved venue and dates. That is how `venue announced soon` is
   visible for the ten legacy templates, and it is what the §8 curl finds. The bar is console chrome — it says
   "not part of the email" and is styled separately from the mail.
3. **`plain_text` is an optional keyword on `check_template`.** A plain-text alternative is a separate artifact
   (a sibling `.txt`), so it cannot be proved from the HTML alone. The route passes
   `templates_store.read_plain_text(name)`; tests pass a literal. With no companion text the check is the PRD's
   warning, not an error.
4. **The subject is stored on `campaigns.email_defaults.subject`.** §5 lists only `campaigns.template_id`, but
   the Goal says the subject is edited here and PRD 43 already defines that field. `POST /templates/{name}/save`
   accepts an optional `campaign` and `subject`; it updates the subject only when that campaign is bound to the
   template being saved. `POST /campaigns/{slug}/template` binds the file and may also set the subject.
5. **Durable template record.** A template is a file; the console also keeps `settings` →
   `_id="template:<id>"` with `{id, name, file, created_at, updated_at}`, following PRD 44's `list:<id>`
   precedent. It is written by bind, save and duplicate, never by a GET. No tenth collection and no schema change.
   This is what makes PRD 43's §7.4 binding testable: deleting the campaign removes neither the record nor the
   file (`test_deleting_a_campaign_keeps_the_template_record_and_its_file`).
6. **`template_id` is the file stem** (`university`, `alumn`, …). The GMailer files have no display-name metadata,
   and inventing "Volunteer info & schedule"-style names would be data invention, so the picker shows the real
   file names. A campaign whose stored `template_id` has no file (the PRD 43 fixtures use `tpl-volunteer-info`)
   renders an honest "is bound, but … is not in GMailer/email/" state instead of an empty editor.
7. **`Insert field` was not built.** The standalone mockup shows it, but inserting text needs more JavaScript and
   §4 puts builders out of scope. The tab shows the eight fields as `.var` chips (the pattern from
   `redesign/volunteer-templates.html`) so the names are visible without a dead button. The "Blocks" segment is
   rendered disabled, matching the mockup without pretending a block editor exists.
8. **CSS append.** `app/static/console.css` had no `.lint.error` rule; `.lint.error span` and a border tint were
   appended after the documented roster section. The copied prefix was not edited, and
   `redesign/assets/console.css` was not touched.
9. **The subject is scanned for unknown merge fields only.** The hardcoded-venue and hardcoded-date rules are
   about the body a recipient reads; a subject with a year is not flagged by this PRD's six checks.
10. **`{name:path}` on the template routes.** Starlette decodes `%2F` before matching, so `../` would 404 and
    never reach a guard; the path converter lets the store's `normalize_name` return the required 400. The
    resolved path is checked a second time, so no request can escape `GMailer/email`.
11. **Commands.** The environment runs tests and the CLI from `.venv`, so §8 was run as
    `.venv/bin/python -m pytest …`; `ruff` is the global binary. `python3 -m …` is not the installed interpreter
    in this checkout.
12. **`.bak` is generated output and is now ignored.** `GMailer/email/.bak/` is a scoped entry in the repository
    `.gitignore`, so a later `git add -A` cannot pick the backups up. The two existing files were kept on disk;
    §7.6 needs them observable, and ignoring a path does not delete it.

### Verification

Full suite, offline (live-DB tests skip without a database):

```
$ .venv/bin/python -m pytest -q
315 passed, 38 skipped, 2 warnings in 19.54s
```

```
$ ruff check app sgc tests
All checks passed!

$ ruff check app sgc mcp
All checks passed!
```

The new tests also pass with no reachable database (fake store, temp template directory, in-memory collections):

```
$ SGC_MONGODB_URI=mongodb://127.0.0.1:27099/nope SGC_DB_NAME=sgc_test \
    .venv/bin/python -m pytest tests/test_template_checks.py tests/test_templates.py -q
36 passed, 2 warnings in 2.06s
```

§8, verbatim (local console on 127.0.0.1:8100 against the disposable `sgc_test` database):

```
$ .venv/bin/python -m pytest tests/test_template_checks.py tests/test_templates.py -q

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
36 passed, 2 warnings in 2.04s
```

```
$ curl -s 'http://127.0.0.1:8100/templates/university.html/preview' | grep -i 'venue announced soon'
<div style="max-width:600px;margin:18px auto 0;padding:8px 12px;border:1px dashed #8a93b2;border-radius:6px;background:#1a1f33;color:#c9d0ea;font:11px/1.5 Arial,sans-serif;text-align:center">Console preview · venue: venue announced soon · dates: dates announced soon · no recipient yet · not part of the email</div></body>
```

```
$ ls GMailer/email/.bak | tail -3
university-20261209-030921-469236.html
university-20261209-030921-488563.html
```

Two saves of `university.html` with its own bytes created those two backups; `git diff GMailer/email/university.html`
is empty, so the live template is byte-identical and no production data was touched. The demo campaign
(`template-demo`) and the one person it references were written only to the disposable local `sgc_test` database.
Saving a venue through `/settings/facts` was demonstrated against a temporary copy of `facts.yaml` under the
workspace (removed afterwards), not the repository file: the same preview URL changed from
`venue: venue announced soon` to `venue: Test Hall, 1 Test Way, Testville, WA 00000` on the next request with no
code edit. The live tab showed the real `university.html` checks: hardcoded address "Building 122" at line 19,
literal date "2026" at line 5, and no `{{unsubscribe_url}}`; a posted preview of
`<p>Hi {{first_name}}, {{event_dates}} at {{venue_line}}.</p>` rendered as
`Hi Aisha, dates announced soon at venue announced soon.`

No headless browser test was possible in round 1: the installed Playwright package had no matching browser
binary. Round 2 used the working MCP Chromium (`/opt/google/chrome/chrome`) and drove the real page with the
same method the reviewer used: a `MutationObserver` on `#template-preview` with
`attributeFilter: ["srcdoc"]`, timing from a real `input` event on the textarea to the `srcdoc` mutation. With
`PREVIEW_MS = 250` the two runs measured **276ms** and **274ms** (the round-1 400ms build measured 418ms). The
iframe body after those runs read `run one Aisha venue announced soon …` and
`run two Aisha dates announced soon …`, so the preview is both fast enough and correct.

### Notes for the next PRD

- **The sender still does not merge.** `GMailer/send_org_emails.py` sends the HTML file verbatim. If PRD 46 (or a
  person) saves a template containing `{{first_name}}`, a real send will deliver the literal token. Either render
  the eight fields at send time or keep the ten live files literal before the first send. This is the highest-risk
  item in this build.
- PRD 46's approve/start must refuse when `check_template` returns an `error` (missing unsubscribe, unknown field,
  hardcoded venue/date). This PRD deliberately allows a save with errors; nothing here blocks a send yet.
- `links.volunteer_signup` and `links.apply` are empty in `facts.yaml`, so `{{signup_link}}` stays visible in the
  preview. `{{ask_amount}}` has no fact or campaign source and is left visible too; the eight-field contract is
  present, but two fields are unresolved until someone supplies data.
- `.bak` grows without bound. It is now ignored by git (`GMailer/email/.bak/`), so it cannot be committed, but a
  retention rule is still a small sensible follow-up.
- No template list screen and no template delete were built: neither is in §3, and files remain the source.
