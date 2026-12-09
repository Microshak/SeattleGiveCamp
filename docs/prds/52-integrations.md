# PRD 52 · Integrations — every outside system, and whether it answers

| Status | Version | Depends on | Size |
|---|---|---|---|
| Ready | 1.0 | PRD 40. Independent of everything else. (read `00-BRIEF.md` first) | ~1 day |

**Goal.** One screen listing every external system this console touches, what each one needs to keep working,
and whether it is working right now — because three of them are broken today and nothing told anyone.

---

## 2 · Context you need

These are the real systems and their real states at the time of writing:

| System | Needs | State |
|---|---|---|
| **Gmail SMTP** | app password per `.env` profile | works — 3,918 sends |
| **Gmail inbox (IMAP)** | OAuth token, no refresh path | token goes stale |
| **email-monitor** | `kb/` directory for retrieval | **broken** — directory missing, 0 vectors, 574 threads unclassified |
| **GiveButter** | API key | **not configured** — no key exists; gifts arrive by CSV |
| **Google Sheets** | service account JSON | **retired** 2026-12-05, replaced by Mongo |
| **Chrome (CDP)** | Chrome running with `--remote-debugging-port=9222` | works |
| **WordPress** | someone else's site | read-only, not ours |
| **MongoDB** | local mongod | works |
| **StackShak LLM** | model files at `/media/microshak/Data2` | **broken** — disk not mounted |
| **Vision (:8080)** | API key; clients send `not-needed` | **misconfigured** — 5 clients get 401 |
| **SearXNG (:8888)** | nothing | works |
| **Telegram** | bot token via `telegram-mcp` | works |
| **Microsoft Graph** | tenant + client secret | **never configured** — 0 attempts |
| **LinkedIn** | `selenium` | **broken** — not installed |

- The honest column: twelve `.env` files hold this console's secrets in plain text in a **public repo**. One of
  them is how the mailbox password ended up in `Notes.md`. The screen must say so rather than showing a green
  tick over it.
- Mockup: `redesign/integrations.html` — 16 tiles in six categories, each with purpose, dependency line, state
  chip and one action.

## 3 · In scope

- `sgc/integrations.py` — a registry: `Integration(key, name, category, purpose, needs, check)` where `check()`
  returns `(state, detail)` and states are `connected | needs_attention | broken | not_configured | retired |
  manual | not_ours`.
- Checks that are real, cheap and safe:
  - SMTP — TCP connect + `EHLO` to `smtp.gmail.com:587`, no auth, 2 s timeout.
  - IMAP — TCP connect to `imap.gmail.com:993`.
  - Mongo — `ping` command.
  - Chrome — `GET http://127.0.0.1:9222/json/version`.
  - SearXNG — `GET http://127.0.0.1:8888/`.
  - Vision — `GET http://127.0.0.1:8080/health` (expects 401 when keyed; that counts as `needs_attention`).
  - LLM — stat the model path; missing directory is `broken` with the path in the detail.
  - email-monitor — check the `kb/` directory exists and count files.
  - LinkedIn — `importlib.util.find_spec("selenium")`.
  - GiveButter / Graph — configuration presence only.
- `GET /settings/integrations` — the tile grid grouped by category, with the stat row
  (Connected / Needs attention / Broken / Not configured) and the nav badge showing the broken count.
- `POST /settings/integrations/test-all` — runs every check, writes one `runs` row, returns the updated grid.
- `POST /settings/integrations/{key}/test` — one check.
- Checks run in a thread pool with a 2 s timeout each; **one slow integration must not hang the page**.
- `tests/test_integrations.py` — registry shape, state mapping, timeout behaviour with a fake slow check, and
  that no check writes to anything.

## 4 · Out of scope

Storing/rotating credentials (that is a separate, bigger decision), OAuth flows, and any check that would send
an email or mutate a remote system. No secret values are ever rendered — only their presence.

## 5 · Data

`runs` (one row per test-all). Optionally `settings.integration_overrides` for manual states
(`not_ours`, `retired`) so a check that will never pass can be marked deliberately.

## 6 · Build

1. `sgc/integrations.py` — registry + checks.
2. `app/routes/integrations.py`.
3. `app/templates/settings/integrations.html`, `partials/integration_tile.html`.
4. `app/templating.py` — expose the broken count to the nav badge.
5. Tests.

## 7 · Acceptance criteria

1. The page lists every integration from the registry, grouped by category, with the stat row matching the
   actual tile states.
2. The nav badge for Integrations shows the number of `broken` integrations and updates after `Test all`.
3. `Test all` completes in under 5 seconds with all integrations down (each check has a timeout; verified with
   a fake check that sleeps 10 s).
4. No secret value appears in the HTML — assert by searching the rendered page for the actual password string
   from a test `.env` fixture.
5. A missing model directory reports `broken` with the path in the detail, not a stack trace.
6. Vision returning 401 reports `needs_attention` with "requires an API key; clients send `not-needed`".
7. A `retired` integration can be marked so deliberately and stops counting as broken.
8. Each tile has exactly one action and it is a POST, never a GET.
9. `pytest -q` passes offline (all network checks mocked in tests).

## 8 · Verification

```bash
python3 -m pytest tests/test_integrations.py -q
curl -s http://127.0.0.1:8100/settings/integrations | grep -c 'class="ltile'   # 16
time curl -s -X POST http://127.0.0.1:8100/settings/integrations/test-all -o /dev/null
curl -s http://127.0.0.1:8100/settings/integrations | grep -cE 'Give[c]amp@[0-9]{2}' || echo "no secret on the page"
```

## 9 · Done means

A broken API key or a missing disk is a coloured tile you see on the way past, not a traceback you find three
weeks later in a script that ran at 3am.

## Execution notes

- **Mockup/design.** `redesign/integrations.html` uses `chip st-slate` for retired, not-ours and the
  IRS row, but `console.css` has no `.st-slate` rule. The screen uses `st-new` (the same slate token
  pair) instead; no CSS was edited. The mockup's decorative `.flow` / `.st` / `.ar` row in the
  credentials card also has no CSS, so that row was left out rather than inventing styles.
- **States.** The PRD's fixed vocabulary has no `static`, so the mockup's “static” IRS row is
  `manual`, like Reddit · Meetup · Discord: a deliberate state that will never answer a network probe.
- **Sample numbers.** The mockup's counts (twelve `.env` files, 574 threads, four workbooks, five
  clients, VRAM, “used” timestamps) are illustrative. None are hardcoded; tiles render registry text
  plus live check details, and stale inventories were left out rather than copied.
- **Tile actions.** The mockup's verbs (Reconnect, Repair, Connect, View archive, Open site,
  Re-import, Install, Send test) imply actions PRD 52 does not define and some would mutate a remote
  system. Every tile's one action is the PRD's POST test endpoint. The header's “Add integration” is
  a disabled button: integration creation is not in scope.
- **Run log.** `sgc/enums.py` has no integration run kind and `sgc/` was not rewritten, so Test all
  records one existing `report` row with `params.source = "settings/integrations"`, per-state
  `counts`, and status `ok` / `partial`.
- **Cache.** GET reuses the last pass for 60 seconds; Test all and a tile test always probe. The
  sidebar badge is that pass's broken count and is absent before the first pass, so a fresh process
  never invents a number.
- **Overrides.** Fixed states (`retired`, `manual`, `not_ours`) are declared in the registry.
  `settings.integration_overrides` was not implemented because §5 marks it optional and §3 defines
  no route or UI for it; criterion 7 is covered by the declaration and a test that marks a formerly
  checked row retired and confirms it stops counting as broken.
- **Shell counts.** `tests/test_app_shell.py` was updated for the now-linked Integrations entry
  (three nav links, twelve “soon” spans); the assertions were adjusted, not removed.
