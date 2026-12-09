# Archive

Things that are no longer part of the live system, kept because history is cheap and re-deriving it is not.

Nothing in here is imported, run, tested or deployed. If you find yourself wanting to `import` from this
directory, the answer is no — copy the part you need into the live tree and give it a reason.

## Convention

`archive/<thing>-<YYYY-MM-DD>/` — one directory per retirement, dated the day it was retired. Each one gets a
`WHY.md` saying what it was, why it went, and what replaced it. That file is the point: six months from now the
question is never "what is this code" but "why did we stop using it".

## Retired so far

| Directory | What it was | Replaced by |
|---|---|---|
| `sheets-2026-12-05/` | The Google Sheets exports that ran every audience before the Mongo migration | `sgc/` + MongoDB |
| `prds-2025-mongo/` | PRDs 24–30, the plan that *built* `sgc/` and moved the Sheets into Mongo | This is history — the migration shipped; those PRDs are done |
| `llm-server-2026-12-08/` | llama.cpp launcher on `0.0.0.0:8080`, model disk missing | Nothing here; StackShak gateway on 8090 |
| `email-monitor-2026-12-08/` | Gmail IMAP → LangGraph → LLM reply/escalate; missing `kb/`, 401s | Nothing yet; conversation history kept |
| `linkedin-2026-12-08/` | Selenium contact scraper and DM bot | `Consulting/` + `Venues/` discovery |
| `mail-service-2026-12-08/` | Microsoft Graph sender with no tenant or app registration | `GMailer/` SMTP sender |
| `sponsorship-spider-2026-12-08/` | Startup-list crawler for sponsorship contacts; dormant | `Consulting/` + `Venues/`; console PRD 51 |
| `formfillerouter-2026-12-08/` | Playwright sponsorship-form filler; never run | `sgc/repo/forms.py`; console PRD 50 |
| `scratch-2026-12-08/` | `debug.html` + `image.png` from the repo root | Nothing |

> Note: comments in `sgc/` still cite “PRD 24”–“PRD 30”. Those numbers refer to the archived files above, not to
> anything in `docs/prds/`, which is a different, later set starting at 40.

Every directory in this table has a `WHY.md` naming the concrete failure that retired it.
