# 00 · BRIEF — read this before any PRD

Every PRD in this directory is written to be executed **on its own**, by an agent or a person who has not read
the others. This file is the only thing you are expected to have read first. It is deliberately repeated from
nothing: if it is not here, it is in your PRD.

---

## 1 · What this system is

**Seattle GiveCamp operations console.** One admin user (Mike, Volunteer & Fundraising Lead), running on his own
machine. It tracks the people and organizations GiveCamp has a relationship with, sends them email at a
controlled pace, posts to volunteer channels, watches money coming in, and keeps the event's facts in one place.

The public website is WordPress and belongs to someone else. This console is the back office.

**Non-goals, permanently:** multi-user, authentication, a public site, an accounting system, project
management for the event itself. Another team runs the event and the nonprofit application process.

## 2 · How these PRDs work

- `00-BRIEF.md` (this file) — shared context. Read once.
- `40-…` through `56-…` — one PRD per deliverable. **Each is independent.** Do not read the others to "get the
  context"; the context you need is repeated in your PRD.
- Soft dependencies are listed as "useful if present" and never as blockers. If the thing does not exist yet,
  build the smallest version your PRD needs and move on.

## 3 · The stack — do not substitute

Python throughout. These are already installed on this machine:

| Use | Package | Version |
|---|---|---|
| HTTP + templates | `fastapi` `starlette` `uvicorn` `jinja2` | 0.137 / 1.3.1 / 0.49 / 3.1.6 |
| Validation | `pydantic` | 2.13.4 |
| Database | `pymongo` | 4.18.3 |
| HTTP client | `httpx` | 0.28.1 |
| Files | `python-multipart` | 0.0.32 |
| Browser automation | `playwright` | 1.62.0 |
| Tests / lint | `pytest` `ruff` | 8.x / 0.11.2 |

`uv` 0.13.10 is available; the system Python is 3.10.12. Write code that runs on **3.10+** unless your PRD says
otherwise. No Node, no build step, no SPA, no ORM, no new dependency without saying why in your PRD's notes.

## 4 · Repo map

```
sgc/                     the kernel — ALREADY EXISTS, do not rewrite
  config.py              settings from .env / environment
  db.py                  Mongo client (one connection, lazily created)
  schema.py              9 collections: validators, indexes, schema apply/check/drop
  enums.py               every status enum — single source of truth
  normalize.py           text/phone/email normalisation
  repo/                  data access: campaigns, organizations, people, outreach,
                         suppressions, channels, forms, runs, settings
  cli.py                 `python -m sgc.cli …` (ping, stats, schema, get, query, channel, campaign, forms, org)
tests/                   123 tests; 80 run offline. pytest. This is the gate.
tools/                   Sheets importers — mostly history now
GMailer/                 the live sender: 12 .env profiles, SMTP, 3,918 sends to date
redesign/                34 static HTML mockups + assets/console.css — THE DESIGN SOURCE
docs/architecture/2026-12-systems-review.html   the review + rationale (11k words)
docs/prds/               you are here
archive/                 retired things, with WHY.md each
```

**There is no `app/` yet.** The console is the thing being built by these PRDs.

### The nine collections

`campaigns` · `organizations` · `people` · `outreach` · `suppressions` · `channels` · `forms` · `runs` ·
`settings`

Field-by-field: `sgc/schema.py`. Enums: `sgc/enums.py`. Do not invent a collection; add a field to
`sgc/schema.py` and re-run `python -m sgc.cli schema apply` if your PRD needs one.

### Real numbers, for judging whether your screen looks right

6,417 nonprofits (6,193 WA / 224 OR, 6,413 with an email) · **3,613 contacted**, 2,804 never · 268 people
(128 volunteers, 268 alumni) · 80 venues, 1 contacted, 0 confirmed · 26 channels · 11 campaigns · 3,918 sends
recorded · suppressions: **0 rows after 3,918 sends** · 12 `.env` mailer profiles.

## 5 · The design source

`redesign/` holds 34 clickable static mockups and `redesign/assets/console.css` (the dark palette: `#0f1220`
page, `#1a1f33` card, `#00d084` accent). **Open the mockup for your screen before you build it.** The HTML is
the specification: layout, copy, empty states, what links where. Port the markup and the CSS class names as-is
where you can — the CSS is already written for dark mode and responds down to 390px.

The reasoning behind each screen is in `docs/architecture/2026-12-systems-review.html` (§8 is the console).

## 6 · Rules that apply to every PRD

1. **No auth, ever.** Bind `127.0.0.1` only. Reject requests whose `Host` header is not localhost. No CORS.
2. **Mutations are POST.** GET renders. Never mutate on GET.
3. **Never send without approval.** Any PRD may compose, queue and dry-run. Pressing send, submitting a grant
   form, or posting to a live channel is a human action in the UI. No exception, no config flag.
4. **The app owns writes.** Only the console writes to `sgc`. Everything else — the MCP server, reports, the
   assistant reading data — goes through a read-only path (see PRD 53).
5. **`facts.yaml` is the single source for event facts** (dates, venue, EIN, tiers, links). Never hardcode a
   date or a venue in a template, a route or a test. If a fact is unknown, render the honest placeholder
   (`venue announced soon`) rather than a stale value.
6. **Empty is a state, not an error.** A new install has 0 rows everywhere. Every screen must look deliberate
   empty, not broken.
7. **Do not invent data in code.** If you need a demo dataset, put it in `tests/fixtures/` and say so.
8. **Never commit a secret.** `Notes.md` and several `.env` files already contain a live password in a public
   repo; do not add to that pile and do not copy secrets into tests or fixtures.
9. **Tests are the gate.** Every PRD lists the tests that must pass. New behaviour needs new tests. Offline
   tests must not touch the network or a live database.
10. **Small surface.** If you find yourself adding an abstraction, check the mockup — the answer is usually
    already on the screen.

## 7 · How to run things

```bash
cd /home/microshak/Source/SeattleGiveCamp

# tests (offline ones must pass with no database)
python3 -m pytest -q

# lint
ruff check sgc tools tests

# database (needs MongoDB running locally)
python3 -m sgc.cli ping
python3 -m sgc.cli stats
python3 -m sgc.cli schema check

# once the app exists (PRD 40)
uvicorn app.main:app --host 127.0.0.1 --port 8100
```

## 8 · The shape of a PRD

Every PRD in this directory has the same sections, and every acceptance criterion is checkable by someone who
was not there when it was written:

```
1  Goal                  one paragraph, no history
2  Context you need      the facts required to do this, self-contained
3  In scope              bullets
4  Out of scope          bullets
5  Data                  fields/collections touched
6  Build                 files to create or change, in order
7  Acceptance criteria   numbered, testable
8  Verification          exact commands + what you should see
9  Done means            the sentence that closes it
```

If you are executing a PRD and something in it is wrong or impossible, **write down what you changed and why in
a `## Execution notes` section at the bottom of that PRD file**. Do not silently deviate; the next person reads
that file, not your chat history.
