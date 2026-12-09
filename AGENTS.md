# AGENTS.md — orientation for any agent working in this repo

Seattle GiveCamp's **operations console**: one admin (Mike, Volunteer & Fundraising Lead), a local-only
FastAPI + Jinja2 back office on `127.0.0.1:8100`, and MongoDB through the `sgc/` kernel. There is no
authentication, no public site and no second user — by design, permanently.

**The console never sends without a human.** It may compose, queue and dry-run. Pressing send, submitting a
grant form or posting to a live channel is a human action in the UI. No config flag changes that. `GMailer/`
is the live sender; the console does not call it on its own.

Read [`docs/prds/00-BRIEF.md`](docs/prds/00-BRIEF.md) first. Its §6 is the ten rules that apply to every
change (loopback only, POST mutations, no send without approval, the app owns writes, `facts.yaml` is the
single source for event facts, empty is a state, no invented data, no secrets, tests are the gate, small
surface). They are not repeated here on purpose.

## What is live

| Path | What it is |
|---|---|
| `app/` | The console: FastAPI app, Jinja templates, routes, the send worker and the assistant. Built by PRDs 40–54. |
| `sgc/` | The kernel — schema, enums, repos, normalisation, CLI. **Do not rewrite it.** Add a field in `sgc/schema.py` and re-apply the schema if a feature needs one. |
| `mcp/sgc-mongo/` | Read-only MCP server (`sgc_ro` user, five read tools). The console keeps the write connection. |
| `GMailer/` | The live SMTP sender (`send_org_emails.py`, 3,918 sends in the ledger) and its `.env` profiles. |
| `tests/` | The pytest gate. Offline tests must pass with no database; live tests skip when Mongo is unreachable. |
| `tools/` | Sheets → Mongo ETL and migration manifests. Mostly history now; keep until it is formally retired. |
| `Venues/` | Venue contact discovery and the call list. Its `--llm` fallback is off (see archive). |
| `volunteer_campaign/` | Meetup/Reddit channel queue, copy and reports. |
| `telegram-mcp/` | Send-only Telegram MCP server. Still here; slated to move to StackShak. |
| `facts.yaml` | Single source for event facts (dates, venue, EIN, tiers, links). Never hardcode these in code or tests. |
| `redesign/` | Design source: 34 static mockups + `assets/console.css`. Build from these; do not invent screens. |
| `docs/architecture/2026-12-systems-review.html` | The review and rationale behind the console. `§8` is the console. |

## What is archived

Everything below is **read-only cold storage** under `archive/`. Never import it, run it, test it or copy it
back into the live tree. Each directory has a `WHY.md` naming the concrete failure; the index is
[`archive/README.md`](archive/README.md).

| Archived path | Retired because |
|---|---|
| `archive/llm-server-2026-12-08/` | Model disk `/media/microshak/Data2` is not mounted; port 8080 is a keyed vision container; every caller got 401. |
| `archive/email-monitor-2026-12-08/` | Missing `kb/` (0 vectors), missing volunteer CSV, LLM 401 → every reply escalated, `InMemorySaver` state died on restart. |
| `archive/linkedin-2026-12-08/` | `selenium` is not installed and was never in `requirements.txt`; the DM script proceeds after an auth failure. |
| `archive/mail-service-2026-12-08/` | Microsoft Graph sender with no tenant/app registration; 0 attempts ever. |
| `archive/sponsorship-spider-2026-12-08/` | Dormant; no runs, no output CSVs; superseded by `Consulting/` + `Venues/`. |
| `archive/formfillerouter-2026-12-08/` | Playwright form filler that never ran (13 pending forms, 0 attempts); its profile facts moved to `facts.yaml`. |
| `archive/scratch-2026-12-08/` | `debug.html` and `image.png` scratch files from the repo root. |

`archive/` is gitignored because some retired exports contain PII. The moves and `WHY.md` files are
force-added deliberately; do not bulk-add the data files in there.

## Run it

```bash
cd /home/microshak/Source/SeattleGiveCamp

# tests — use the repo venv; the system python3 has no pytest here
.venv/bin/python -m pytest -q

# lint
ruff check app sgc mcp

# console
uvicorn app.main:app --host 127.0.0.1 --port 8100

# kernel CLI
.venv/bin/python -m sgc.cli ping
.venv/bin/python -m sgc.cli stats
.venv/bin/python -m sgc.cli schema check
```

The repo `.env` points at the **live production Atlas cluster**: treat it as read-only and never point a
destructive test at it. For local work use a throwaway Mongo:

```bash
export SGC_MONGODB_URI=mongodb://127.0.0.1:27017/sgc_test
export SGC_DB_NAME=sgc_test
```

The stack is Python 3.10+, FastAPI/Starlette/Jinja2, pydantic, pymongo, httpx and pytest/ruff. No Node, no
build step, no SPA, no ORM, and no new dependency without a reason recorded in the PRD.

## Secrets

`Notes.md` and every `.env*` file live in a **public** repository and must never gain a new secret. The root
`.env` holds the production Atlas URI — it is untracked, read-only, and must stay that way. The credentials
that must be rotated by hand are listed in [`SECURITY.md`](SECURITY.md); never repeat a secret value in code,
tests, fixtures, docs, logs or chat.

## Where to look next

- [`docs/prds/README.md`](docs/prds/README.md) — the current PRD set (40–56), the index and the executed table.
- [`docs/skills/README.md`](docs/skills/README.md) — skills live in StackShak, not here.
- [`README.md`](README.md) — the public-facing project readme.
