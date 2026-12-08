# PRD 55 · Archive, agents and skills — clearing the decks

| Status | Version | Depends on | Size |
|---|---|---|---|
| Ready | 1.0 | nothing (read `00-BRIEF.md` first) | ~half day |

**Goal.** Move the dead modules into `archive/` with a `WHY.md` each, retire the stale documentation, and bring
the agent-facing docs up to date so that a coding agent (or a person) landing in this repo is told the truth
about what is live.

---

## 2 · Context you need

- `archive/` exists with a convention: `archive/<thing>-<YYYY-MM-DD>/` plus a `WHY.md` in each directory saying
  what it was, why it went, what replaced it. `archive/README.md` holds the index table.
- These are **dead or unreachable** and are named in the systems review:

| Path | Why it is dead |
|---|---|
| `llm-server/` | Model path `/media/microshak/Data2` does not exist; port 8080 is owned by a keyed vision container; all five clients send `api_key="not-needed"` and get 401 |
| `email_monitor/` | 574 threads and 534 logs of history; `kb/` directory missing so 0 vectors are indexed; uses `InMemorySaver` so nothing persists |
| `linkedin/` | Requires `selenium`, which is not installed and is not in `requirements.txt` |
| `Fundraising/mail_service/` | Microsoft Graph sender with no tenant and no client secret; 0 attempts ever |
| `sponsorship-spider/` | Dormant; no runs recorded |
| `FormFillerouter/` | Never run; 0 attempts |
| `debug.html`, `image.png` at the root | Scratch files |

- **Do not archive** `sgc/`, `tools/`, `tests/`, `GMailer/`, `Venues/`, `volunteer_campaign/`, `telegram-mcp/`,
  `redesign/`, `docs/` — those are live or are the design source.
- `GMailer/AGENTS.md` is out of date: it documents a Google service account for Sheets (retired) and says
  credentials live in `.env` "and should not be committed" while `.env.*` files *are* committed.
- There is **no root `AGENTS.md`**. A coding agent currently has to discover the conventions by reading code.

## 3 · In scope

**A. Archive**
- For each dead path above: `git mv` into `archive/<name>-2026-12-08/`, write that directory's `WHY.md` (5–12
  lines: what it was, why it stopped working, what replaced it, what is worth rescuing if anything).
- Update `archive/README.md`'s table with each move.
- Leave a one-line pointer where a module used to be **only** if something still imports it — check first with
  `grep -rn "email_monitor\|llm-server\|FormFillerouter" --include=*.py --include=*.md .` and record the result.

**B. Agents and skills**
- Create root `AGENTS.md` — the canonical orientation for any agent working here:
  what the project is, what is live vs archived, the stack, how to run tests, the ten rules from
  `docs/prds/00-BRIEF.md` §6 (link to it rather than duplicating), where the design source lives, and the one
  sentence that matters most: **the console never sends without a human**.
- Rewrite `GMailer/AGENTS.md` so it describes the **current** sender: 12 `.env` profiles, `send_org_emails.py`,
  the `event_key` claim, SMTP via app password, and an explicit security warning that these `.env` files are
  committed and contain a live password that must be rotated.
- Add a `docs/prds/README.md` index (if not already present when you start) listing every PRD with a one-line
  description and its soft dependencies.
- **Skills**: the query skill lives in StackShak, not here. In this PRD, only add `docs/skills/README.md` stating
  that skills are maintained in `/media/microshak/Data3/StackShak` and pointing at PRD 53's MCP server as the
  interface. Do not copy skill files into this repo.

**C. Secret hygiene (do this, it is cheap)**
- `Notes.md` is tracked in a **public** GitHub repo and contains the plaintext password `Givecamp@26` for
  `Michael@SeattleGiveCamp.org`. Do **not** rewrite history in this PRD. Instead:
  1. Replace the password in `Notes.md` with `REDACTED — rotate`.
  2. Add `Notes.md` to a `SECURITY.md` list of "credentials that must be rotated".
  3. State in `AGENTS.md` that `.env*` and `Notes.md` are public and must never gain a new secret.

## 4 · Out of scope

Deleting anything permanently (archive = move, never `rm`), git history rewriting, rotating the actual
credentials (that is a human step), and moving the MCP/skill code (it lives in StackShak).

## 5 · Data

None. This PRD touches files and git history only.

## 6 · Build

1. `grep` for imports/references of each dead module; record in the PRD's Execution notes.
2. `mkdir -p archive/<name>-2026-12-08` + `git mv` + `WHY.md` for each of the seven.
3. Update `archive/README.md`.
4. Write root `AGENTS.md`.
5. Rewrite `GMailer/AGENTS.md`.
6. Write `docs/prds/README.md` index.
7. Write `docs/skills/README.md`.
8. Redact `Notes.md`, add `SECURITY.md`.

## 7 · Acceptance criteria

1. All seven dead paths are gone from the repo root and present under `archive/<name>-2026-12-08/`, each with a
   `WHY.md` that names the failure (e.g. "model disk not mounted") rather than saying "unused".
2. `archive/README.md` lists every archived directory.
3. Nothing in `sgc/`, `tools/`, `tests/`, `app/` imports an archived module: `python3 -m pytest -q` still passes.
4. Root `AGENTS.md` exists and contains: what is live, what is archived, the test command, a pointer to
   `docs/prds/00-BRIEF.md`, and the no-send rule.
5. `GMailer/AGENTS.md` no longer mentions Google Sheets or a service account, and does warn that the `.env`
   files are committed with a live password.
6. `Notes.md` contains no password; `SECURITY.md` lists what must be rotated.
7. `docs/prds/README.md` lists every PRD in the directory, with one line each, and every link resolves.
8. `docs/skills/README.md` exists and points at StackShak.
9. `git status` shows moves (renames) rather than delete+add for the archived directories.

## 8 · Verification

```bash
python3 -m pytest -q
ls archive/ | sort
grep -c "WHY.md" archive/*/WHY.md 2>/dev/null || find archive -name WHY.md | wc -l   # 7+2
grep -rn "Givecamp@" . --include=*.md || echo "no password in markdown"
grep -rln "import selenium" . || echo "no selenium imports left"
test -f AGENTS.md && head -5 AGENTS.md
```

## 9 · Done means

The repo root contains only things that run, everything that does not run is in `archive/` with a paragraph
explaining why, and a new agent reading `AGENTS.md` in ninety seconds knows the rules and where the bodies are
buried.
