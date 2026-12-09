# PRD 54 · Assistant — a chat in the corner that shows the plan first

| Status | Version | Depends on | Size |
|---|---|---|---|
| Ready | 1.0 | PRD 40 minimum. Useful: 43, 44, 46. (read `00-BRIEF.md` first) | ~3 days |

**Goal.** A floating chat button in the lower-right corner of every screen. You ask it to do something in plain
language ("make me a new campaign but copy the 2026 template and volunteers") and it answers with a **plan** —
each change on its own line — then applies it only when you press the button. It can build and fill. It can
never send.

---

## 2 · Context you need

- One assistant, scoped by the screen you are on: in Campaigns it knows campaigns, lists and templates; in Grants
  it knows grants and the form profile. It is not an omnipotent box.
- Every write it performs goes through the **same HTTP endpoints the UI uses**. It is not a second data path;
  it is a second caller. That is what keeps its behaviour honest and testable.
- The pattern is `plan → confirm → apply → report`, and the plan is a data structure, not prose:
  `[{op: "create_campaign", ...}, {op: "copy_list_from", ...}, {op: "copy_template_from", ...},
  {op: "set_delivery", ...}]`. Each op names what it touches and what it leaves alone.
- **Hard rule:** there is no op for sending, submitting, or posting. If the model proposes one, the executor
  rejects it with "that is a human action" and the UI says so.
- Undo applies the plan's inverse as a unit; if any inverse fails, report which one and leave the rest alone.
- Mockup: `redesign/assistant.html` (open, in Campaigns, with the exact conversation) and
  `redesign/assistant-what.html` (scope + the two rules).

## 3 · In scope

**A. UI**
- Floating `.fab` bottom-right on every page (mint **✦ Ask**; when open it becomes **× Close** in red).
- Popover `.drawer` anchored bottom-right, 394px, max-height `100vh − 132px`, message list scrolls.
- Message types: user bubble, assistant bubble, **plan card** (steps + note + `Apply` / `Change` buttons),
  result card (done + `Open` / `Undo`).
- Context line in the header: "Volunteers → Campaigns · knows the current screen".
- No JS framework: one plain module, fetch + DOM. Keyboard: Enter sends, Esc closes.

**B. Server**
- `POST /assistant/ask` — body `{message, route, context_ids}`. Returns `{reply, plan: [...]}` or
  `{reply}` when it is only answering a question.
- `POST /assistant/apply` — body `{plan_id}`. Executes ops in order via the internal HTTP endpoints, returns
  per-op results, and stores the inverse plan for undo.
- `POST /assistant/undo` — body `{plan_id}`.
- `sgc/assistant/planner.py` — turns natural language into a plan. Two modes:
  - **rule mode** (default, no model needed): pattern matching for the documented intents — new campaign from
    copy, rename, duplicate, delete, add people, change interval. Deterministic and testable.
  - **model mode** (optional): if `SGC_LLM_URL` is configured, ask the model to propose a plan, then validate it
    against the same schema and op allowlist. A model answer that fails validation is rejected, never executed.
- `sgc/assistant/ops.py` — the op schema and an executor per op, each calling the HTTP layer.
- `sgc/assistant/guards.py` — the allowlist, the destructive-op rules (delete always produces a confirm plan
  first), and the "no send" rejection.
- `tests/test_assistant.py` — intent → plan for the documented phrases, apply → undo round trip, and rejection
  of every forbidden op.

## 4 · Out of scope

Conversation memory across sessions, streaming responses, voice, and any op that sends, submits or posts. No
autonomous background behaviour — it acts only when asked and only after Apply.

## 5 · Data

`settings` (stored plans by id, for undo), `runs` (one row per applied plan with the ops). Everything else is
touched through existing endpoints.

## 6 · Build

1. `sgc/assistant/ops.py` — `Op` dataclass, registry, validation.
2. `sgc/assistant/guards.py` — allowlist + forbidden set + destructive rules.
3. `sgc/assistant/planner.py` — rule mode first; model mode behind a config flag.
4. `sgc/assistant/executor.py` — apply/undo via internal calls (`httpx.ASGITransport` against the app, so it is
   the real routes).
5. `app/routes/assistant.py`.
6. `app/templates/partials/assistant.html` (fab + popover shell), `app/static/assistant.js`.
7. Tests.

## 7 · Acceptance criteria

1. The **✦ Ask** button appears bottom-right on every page and opens a popover above it with a 23px gap; the
   button becomes **× Close**. Closing returns focus to the page, not to the top.
2. Typing *"make me a new campaign but copy the 2026 template and volunteers"* returns a plan with exactly four
   steps: create campaign, copy list, copy template, set delivery — and nothing is written until Apply.
3. The plan card states, in the UI: the copies are copies (not links) and the state is draft.
4. Pressing Apply performs the four ops through the real endpoints and returns a result card with the new
   campaign's link and an Undo button.
5. Undo reverses all four as a unit; afterwards the campaign no longer exists and the source list/template are
   unchanged.
6. `"delete the student groups campaign"` produces a **confirm plan** naming the send-record count and what
   survives (list + template), and does not delete until confirmed.
7. Any op in the forbidden set (`send`, `submit`, `post_channel`, `approve`) is rejected server-side with 422
   and the message "that is a human action", even if a model proposes it.
8. In rule mode (no model configured) all documented intents work; an unrecognised request gets an honest
   "I can't do that yet — here is what I can do here" with the section's capabilities.
9. The assistant never issues a request to a chunk of the app it is not scoped to (test asserts the route
   context is used).
10. `pytest -q` passes with no model configured and no network.

## 8 · Verification

```bash
python3 -m pytest tests/test_assistant.py -q
curl -s -X POST http://127.0.0.1:8100/assistant/ask -H 'content-type: application/json' \
  -d '{"message":"make me a new campaign but copy the 2026 template and volunteers","route":"/volunteers/campaigns"}' | python3 -m json.tool | head -20
grep -rn "send\|submit" sgc/assistant/guards.py | grep -i forbidden
```

## 9 · Done means

You can ask for something in a sentence, see exactly what it will do before it does it, undo it if it is wrong
— and it is structurally incapable of sending an email or submitting a form on your behalf.

---

## Execution notes

Executed 2026-12-08. Everything below is what the next reader needs and what changed from the text above.

### Files

New: `sgc/assistant/{__init__,ops,guards,planner,executor}.py`, `app/routes/assistant.py`, `app/assistant_stores.py`,
`app/templates/partials/assistant.html`, `tests/test_assistant.py`, `tests/fixtures/assistant_demo.json`.
Changed: `app/main.py` (router), `app/templates/base.html` (partial + one shared script tag), `app/static/console.js`
(the assistant handler), `app/static/console.css` (appended section 24 only), `sgc/enums.py` (two `RUN_KINDS`),
`tests/conftest.py` (the fake campaign store gained `audience_add`/`audience_remove`/`members`),
`tests/test_reporting.py` and `tests/test_integrations.py` (two assertions scoped, see below).

### Deviations from the text above, and why

1. **`app/static/assistant.js` is not a second file.** The console has exactly one JavaScript file, and §7.1 needs
   the Ask button on *every* screen, so the handler lives in `app/static/console.js` (a sixth section, still one
   defer tag, no inline script, no CDN) and the shell lives in `app/templates/partials/assistant.html`, included
   from `base.html`. `base.html` now carries the single `<script src="/static/console.js" defer>` as the default
   `{% block scripts %}`; the nine templates that already override that block keep their own identical tag, so
   every page has exactly one.
2. **The 23px gap is measured, not copied as `86px`.** The mockup's drawer CSS is the always-open prototype
   (`bottom:86px`); here the drawer is `[hidden]` until the button is pressed. On open, `console.js` sets
   `bottom = viewportHeight − fab.top + 23`, measured from the real button (41.5px tall at 1440×900 → 86.5px).
   Browser check: `fab.top − drawer.bottom = 23` at 1440×900 and at 390×844. Closing with × or Esc returns focus
   to `main.page` (not `<body>`, not the document top) and does not scroll.
3. **`app/assistant_stores.py` is new.** §5 says "settings (stored plans by id)"; the store and the one `runs`
   audit writer are behind `get_plan_store()` / `get_audit_log()` dependencies so the offline tests never open a
   connection. A plan is `settings` → `assistant_plan:<uuid hex>`. Two `RUN_KINDS` were added: `assistant.apply`
   and `assistant.undo` (the `runs` validator is generated from the enum, so `schema apply` is required on an
   existing database).
4. **The list copy is one request per member.** The app has no bulk "copy this campaign's list" endpoint, and §2
   requires the ops to go through the endpoints the UI already uses, so `copy_list_from` calls the real
   `POST /campaigns/{slug}/audience/add` once per member (a 409 "already on the list" counts as copied). The
   template copy uses the existing `POST /templates/{name}/duplicate?…` route; delivery, rename, duplicate and
   delete use the existing JSON-capable POSTs. Nothing is written directly to Mongo.
5. **Undo of the template copy leaves the copied file.** The app has no route that deletes a template file, so the
   inverse plan has no step for it and the result card says so. Undo *does* remove the people the plan added and
   deletes the campaign it created, so the source list, source template and source campaign are unchanged
   (§7.5 verified). Two durable records also survive, by design of earlier PRDs: `settings` → `list:<new slug>`
   and `template:<new id>` are never deleted when a campaign is deleted.
6. **`confirmation_required` on apply is 409, not 422.** That matches `POST /campaigns/{slug}/delete`, which
   already answers 409 when `confirm` is missing. The four forbidden ops are still 422 with the exact sentence.
7. **The "what it can do" page (`assistant-what.html`) was not built.** §6 lists no route or template for it, and
   the capability list it documents is carried by the chat itself: the section's capabilities are in the
   unrecognised-request reply (§7.8) and on the four suggestion chips. On a screen with no ops the reply says so
   and names where the campaign actions live.
8. **Two existing tests were scoped, not weakened.** The shared script tag on every page broke PRD 44's
   "no `<script>` at all" assertion on the report (`tests/test_reporting.py`): it now asserts exactly one
   same-origin tag and still no inline script and no external request. The global popover sits below `</main>`, so
   `tests/test_integrations.py`'s tile-block extraction is bounded to `</main>` before counting a tile's forms and
   buttons. Both keep their original intent.
9. **No demo data in code.** The curl/browser example needs rows, so they live in `tests/fixtures/assistant_demo.json`
   (labelled) and are seeded only into a disposable local `sgc_test` database; the demo template files go to
   `dist/assistant-templates/` (git-ignored) via `SGC_TEMPLATES_DIR`, so the repository's `GMailer/email` is never
   touched by a demo apply.
10. **Rule mode's intents.** "new campaign from a copy" is `make/create/build … campaign` plus a source matched by
    name/year tokens; the proposed name substitutes the event year from `facts.yaml` (never a literal) into the
    source name. Rename ("rename … to X"), duplicate, delete, add people (addresses matched against the roster,
    unknown ones reported and left out), change interval ("N minutes/seconds") and "who has not been asked yet?"
    (read-only answer, no plan) are all in `sgc/assistant/planner.py`. A campaign whose start date is in the past is
    refused for a pace change, because the delivery route refuses a past start.
11. **Model mode** posts an OpenAI-compatible chat request to `SGC_LLM_URL` (key `SGC_LLM_KEY`, model
    `SGC_LLM_MODEL`) read from the environment at call time; nothing is written to a file. A plan that fails the
    allowlist or the op schema is refused with 422; a transport/parse failure falls back to rule mode. It was
    tested with the model function patched — no live model was contacted and no endpoint credential exists in the
    tree.
12. **Copy polish:** the executor's done message pluralises send records ("1 send record" / "7 send records"),
    and a rename or a pace change still returns an Open link for the campaign it changed.

### Verification performed

- `.venv/bin/python -m pytest tests/test_assistant.py -q` → **40 passed**.
- `.venv/bin/python -m pytest -q` with the local `sgc_test` MongoDB → **601 passed** (the 40 live-DB tests run
  because the local host is allowed); with an unreachable local port (no database) → **561 passed, 40 skipped**
  (the previous 521 plus this PRD's 40 offline tests).
- `ruff check sgc tools tests app` → **All checks passed.**
- The §8 curl against a local server returns the four-step plan (create, copy list, copy template, set delivery),
  the "Copies, not links" note and `apply_label: Create draft campaign`.
- Real Chromium (MCP): the ✦ Ask button opens the 394px popover with a measured 23px gap; the fab becomes
  × Close; Enter sends; × and Esc close and focus lands on `main.page`; the plan card renders 4 steps, the note,
  Apply/Change; Apply produces the result card with a working Open link and Undo; Undo removes the campaign (the
  campaign URL 404s afterwards) and leaves the source list/template unchanged; the delete phrase produces the
  confirm plan with "1 campaign, 7 send records. Keeps the list … and the template …" and deletes only after
  pressing the red button; "send the campaign now" is refused with the human-action sentence, and the same sentence
  appears on the grants screen as a scoped refusal (no campaign plan).

### For the next PRD

- Any screen that scans the whole rendered document for forms/buttons/links must bound itself to `</main>`: the
  assistant popover is global chrome below it.
- Every page now has one `<script>` tag; tests that assert a page has none must count exactly that tag instead.
- Do not hardcode the event year, EIN or donate URL in `app/` or `sgc/` (`test_facts.py` greps for them), and do not
  use the word "restore" in `app/` (`test_mcp_readonly.py` greps for it).
- A new section with assistant ops needs an entry in `ops.SECTION_PATHS` (the path allowlist) and its own `OpSpec`s;
  the scope check is enforced by section, so a campaign op planned on another screen is refused.
- Stored plans use `settings` keys prefixed `assistant_plan:`; anything that enumerates settings keys should skip
  that prefix.
- The demo seed leaves `dist/assistant-templates/`, `sgc_test` rows and `assistant_plan:*` documents behind; all are
  disposable and none are in git.
