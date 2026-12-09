# PRDs — the console build

Seventeen PRDs for building the GiveCamp operations console from the reviewed design in `redesign/`. They are
written to be executed **one at a time, by someone who has not read the others.**

## How to use them

> **Delegating to a coding agent?** Use [`AGENT-PROMPT.md`](AGENT-PROMPT.md) — it has the orchestrator prompt and
> the per-PRD subagent prompt, already written to be pasted in.

1. **Read [`00-BRIEF.md`](00-BRIEF.md) first.** It is the shared context: stack, repo map, data model, the ten
   rules, how to run things. Every PRD assumes you have read it and nothing else.
2. **Pick one PRD.** Read only that file. It repeats the context you need for its own task.
3. **Follow the acceptance criteria.** They are numbered and checkable by someone who was not there.
4. **Leave notes.** If you had to deviate, add an `## Execution notes` section at the bottom of that PRD file
   saying what you changed and why. The next person reads the file, not your chat history.

Soft dependencies are listed per PRD as "useful if present" — never as blockers. If a thing you need does not
exist yet, build the smallest version of it inside your PRD and say so.

## The set

Files opened by the build live in this directory unless the link says `completed/`. A PRD that has shipped may
have been moved to [`completed/`](completed/), or may still be here with a close-out note there.

| # | PRD | Delivers | Size |
|---|---|---|---|
| 40 | [Console foundation](completed/40-console-foundation.md) | FastAPI + Jinja app, shell, dark CSS, nav, empty roster | 1 d |
| 41 | [Facts](completed/41-facts.md) | `facts.yaml`, renderers, Facts screen, `dist/facts.json` | ½ d |
| 42 | [Rosters](completed/42-rosters.md) | Editable volunteers (268) and nonprofits (6,417), CSV import | 2 d |
| 43 | [Campaigns](completed/43-campaigns.md) | The object + create / rename / duplicate / delete | 1½ d |
| 44 | [Campaign audience](completed/44-campaign-audience.md) | Tab 1: lists, membership, the skip breakdown | 1½ d |
| 45 | [Campaign template](completed/45-campaign-template.md) | Tab 2: editable HTML, live preview, checks | 1 d |
| 46 | [Campaign pipeline](completed/46-campaign-pipeline.md) | Tabs 3–4: pace, estimate, approval, send worker | 2 d |
| 47 | [Websites & listings](completed/47-listings.md) | Channel tiles that drive real Chrome and stop before submit | 2 d |
| 48 | [Communities](completed/48-communities.md) | 17 room tiles: post where possible, honest steps where not | 1½ d |
| 49 | [Volunteer report](completed/49-volunteer-report.md) | Four tabs + inline-SVG chart, every number a link | 1 d |
| 50 | [Grants](completed/50-grants.md) | Tiles by due month + the form that fills itself | 2 d |
| 51 | [Sponsors](completed/51-sponsors.md) | Pipeline + the benefits-owed checklist | 1 d |
| 52 | [Integrations](completed/52-integrations.md) | 16 external systems and whether they answer | 1 d |
| 53 | [Data & backups](completed/53-data-backups.md) | Manual Mongo dumps (keep 3) + read-only MCP server | 1 d |
| 54 | [Assistant](completed/54-assistant.md) | Corner chat: plan → apply → undo, never sends | 3 d |
| 55 | [Archive & agents](completed/55-archive-and-agents.md) | Dead modules to `archive/`, root `AGENTS.md`, secrets | ½ d |
| 56 | [Run it](completed/56-runbook.md) | systemd user units, `doctor`, heartbeat | ½ d |

**Total:** ~22 days of focused work. Nothing here needs a server, a cloud account, or a second person;
everything runs on the laptop.

## Completed and closed-out files

| File | One line |
|---|---|
| [completed/40-console-foundation.md](completed/40-console-foundation.md) | PRD 40 in full, with its execution notes — the console foundation shipped. |
| [completed/41-facts.md](completed/41-facts.md) | Close-out note for PRD 41: PRD 45 verified the two clauses it deferred. |
| [completed/49-volunteer-report.md](completed/49-volunteer-report.md) | Close-out note for PRD 49: PRD 54's shared `console.js` revised its literal no-`<script>` check. |

## Suggested order

`40 → 41 → 42 → 43 → 44 → 45 → 46` builds a working send loop. `47, 48, 49` are independent of each other and
can be done in any order after 40. `50, 51` need 41; `52, 53` need only 40; `54` needs 43–46 to be useful;
`55` can be done any time; `56` last.

## What is deliberately not here

No authentication PRD (there is none, on purpose). No Inbox, Outbox, Today dashboard, Reports page, Organizations
cross-view, Donations ledger, Logistics, Schedule, Jobs, Applications or Projects — each was removed in the
design review, and `docs/architecture/2026-12-systems-review.html` §8.1 records why. If you feel the need to
build one, read that section first.

## Executed PRDs

Move a completed PRD to `docs/prds/completed/` and tick it in this table. Leave the file unchanged otherwise —
the execution notes are the interesting part.

A PRD is ticked only after every §7 criterion was re-run by the build lead against the committed tree, not on
the implementing agent's report.

| # | PRD | |
|---|---|---|
| 40 | Console foundation | ✅ |
| 41 | Facts | ✅ |
| 52 | Integrations | ✅ |
| 53 | Data & backups | ✅ |
| 42 | Rosters | ✅ |
| 43 | Campaigns | ✅ |
| 44 | Campaign audience | ✅ |
| 45 | Campaign template | ✅ |
| 46 | Campaign pipeline | ✅ |
| 47 | Websites & listings | ✅ |
| 48 | Communities | ✅ |
| 49 | Volunteer report | ✅ |
| 50 | Grants | ✅ |
| 51 | Sponsors | ✅ |
| 54 | Assistant | ✅ |
| 55 | Archive & agents | ✅ |
| 56 | Run it | ✅ |
