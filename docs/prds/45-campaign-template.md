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
