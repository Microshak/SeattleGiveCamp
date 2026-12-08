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
