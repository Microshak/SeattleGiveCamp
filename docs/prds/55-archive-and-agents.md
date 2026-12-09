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
- `Notes.md` is tracked in a **public** GitHub repo and contains the plaintext password for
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
grep -rnE "Give[c]amp@[0-9]{2}" . --include=*.md || echo "no password in markdown"
grep -rln "import sele[n]ium" . || echo "no selenium imports left"
test -f AGENTS.md && head -5 AGENTS.md
```

## 9 · Done means

The repo root contains only things that run, everything that does not run is in `archive/` with a paragraph
explaining why, and a new agent reading `AGENTS.md` in ninety seconds knows the rules and where the bodies are
buried.

---

## Execution notes

Executed 2026-12-08 against the committed console tree (561 passed / 40 skipped before the change). §8 was run
with `.venv/bin/python -m pytest -q` because that is the only interpreter with pytest installed here; `ruff` is
the global binary.

### §6.1 — references found before the move

`grep -rn "email_monitor\|llm-server\|FormFillerouter" --include=*.py --include=*.md .` (excluding `.git` and
`.venv`) found live-looking references, not only history:

- `tests/test_claim_flow.py` imported `email_monitor.ledger` (bounce suppression helpers).
- `tests/test_forms.py` imported `FormFillerouter.targets_db`.
- `Venues/venue_contacts.py` inserted `llm-server` on `sys.path` and imports
  `llm_server.ensure_llm_server` inside `llm_extract()`'s try/except (the optional `--llm` path).
- `tools/transforms.py` read `FormFillerouter/givecamp_profile.yaml`; so did
  `volunteer_campaign/copy_generator.py`.
- `sgc/integrations.py` still computes `DEFAULT_EMAIL_MONITOR_KB = REPO_ROOT / "email_monitor" / "kb"` and
  `check_email_monitor()` — a path, not an import; the integrations screen shows the missing `kb/` path.
- `Fundraising/sponsorship-spider/spider.py` and `FormFillerouter/main.py` imported `llm_server`, but both
  moved with the archive.
- The rest are historical (`docs/mongo-migration/`, `archive/prds-2025-mongo/`, the systems review and the
  PRDs themselves). `linkedin` matches in `sgc/` are channel/platform names and profile URLs, not imports;
  `Consulting/normalize.py`'s "debug.html snapshot" is a provenance note.

No pointer file was left at an old root path. The one live import is annotated in place:
`Venues/venue_contacts.py` now carries a comment naming the archive and explaining that the failed import is
the intended regex-only path.

### What moved (all `git mv`, shown as renames in `git status`)

| From | To |
|---|---|
| `llm-server/` | `archive/llm-server-2026-12-08/` |
| `email_monitor/` | `archive/email-monitor-2026-12-08/` |
| `linkedin/` | `archive/linkedin-2026-12-08/` |
| `Fundraising/mail_service/` | `archive/mail-service-2026-12-08/` |
| `Fundraising/sponsorship-spider/` | `archive/sponsorship-spider-2026-12-08/` |
| `FormFillerouter/` | `archive/formfillerouter-2026-12-08/` |
| `debug.html`, `image.png` | `archive/scratch-2026-12-08/` |

`sponsorship-spider/` is not at the repo root — it lives at `Fundraising/sponsorship-spider/`; that is the
path that moved. The two scratch files share one dated directory, matching the `scratch-<date>/` row in the
old schedule. The table's seven rows therefore became seven archive directories.

The two pre-existing archive directories (`sheets-2026-12-05/`, `prds-2025-mongo/`) had no `WHY.md`; §8
expects 7+2 = 9, so each got a short factual one. `archive/` is gitignored (PII in the old Sheets export), so
the `WHY.md` files and `archive/README.md` were force-added. Ignored working files inside the moved trees
(thread store, `.env`, LinkedIn contacts CSV, `givecamp_profile.yaml`) moved on disk but stay out of git.

### Code and test edits required by criterion 3

- `tests/test_claim_flow.py`: the assertions that used `email_monitor.ledger` now use live code —
  `GMailer.clean_bounces.suppress_bounce` / `extract_bounced_address` for the bounce path, and
  `sgc.repo.suppressions.suppress` for the manual sponsor suppression.
- `tests/test_forms.py`: removed `test_record_submission_creates_outreach_form_event` (it tested the archived
  `FormFillerouter.targets_db.record_submission` adapter) and the `targets_db` import; the gspread guard now
  imports only `Consulting.normalize`. The suite moves 561p/40s → 561p/39s because that test required a live
  database and was the one skip removed.
- `tools/transforms.py`: `settings_seeds()` reads `facts.yaml` instead of the archived profile.
  `test_transform` now asserts the facts year (2027) and no venue instead of the stale profile's 2026 and
  Microsoft Building 122.
- `volunteer_campaign/copy_generator.py`: `_load_profile_text()` reads `facts.yaml`. The archived profile's
  mission/social fields are not in `facts.yaml`, so the prompt block is shorter and cannot carry a stale venue.

### Documentation

- Root `AGENTS.md` created: live vs archived tables, test/lint/run commands, a link to `00-BRIEF.md` §6 and the
  ten rules, the design source, the secret rule, and the no-send rule.
- `GMailer/AGENTS.md` rewritten for the current SMTP sender; it no longer mentions Google Sheets or a service
  account.
- `docs/prds/README.md`: set-table links repaired (40 now links to `completed/`; 41 and 49 link to their full
  flat PRDs), a one-line completed-files table added for `completed/40`, `completed/41`, `completed/49`, and the
  Executed PRDs tick table preserved verbatim — nothing un-ticked.
- `docs/skills/README.md` created: skills live in `/media/microshak/Data3/StackShak`, the interface is the
  read-only `mcp/sgc-mongo/` server, no skill files are vendored here.

### Secret hygiene

- `Notes.md` line 4 replaced with a pointer to `SECURITY.md`; the value is not repeated.
- `SECURITY.md` lists five credentials to rotate and says the mailbox password is already in public git
  history, so scrubbing the file did not un-leak it. It deliberately contains no secret value.
- The full value was also present in this PRD's §3C and in the systems review HTML; both were replaced with
  `REDACTED — rotate`. `docs/prds/52-integrations.md` had the full value in its verification grep; it is now
  `grep -cE 'Give[c]amp@[0-9]{2}'`, which still catches the credential if a page renders it.
- The §8 password and selenium greps were self-matching: each command contained the literal it searched
  for (and PRD 52 held the full password), so their own expected output was impossible. They are now
  `grep -rnE "Give[c]amp@[0-9]{2}"` and `grep -rln "import sele[n]ium"`, which still match the real thing but
  not their own source text. Those two lines are the only spec text changed in §8.

### Notes for the next PRD

- `sgc/integrations.py` still probes `email_monitor/kb`; after this archive the screen reads "broken — kb/
  directory missing" rather than "retired". It is a path, not an import, and `sgc/` was left untouched.
- `Venues/venue_contacts.py --llm` still tries the archived `llm_server`; it now prints
  `[llm] skipped: No module named 'llm_server'` and falls back to regex. Rename or remove the flag in a
  follow-up.
- `archive/` is gitignored; any future archived file must be `git add -f`ed or it will never be committed.
- The root still has `models` (dangling symlink), `Daily.md`, `TODO.md`, `brainstorm*.md`, `SECRET.md`,
  `dist/`, `migration/` and `.playwright-mcp/`. They were not in PRD 55's seven-row list and were left alone.
- `GMailer/.env*` are not tracked at this HEAD (only `.env.example` is); the PRD and the brief say they are.
  `GMailer/AGENTS.md` says plainly that they hold a live app password repeated across the eleven profiles and
  must be treated as committed and leaked, which is the safe operational reading; a later doc pass may want to
  reconcile the "committed" wording with `git ls-files`. This is a different credential from the `Notes.md`
  mailbox password: the sender account is `roshak@gmail.com`, not `Michael@SeattleGiveCamp.org`.
- `docs/prds/completed/` holds close-out notes for 41 and 49 while the full PRDs remain flat; the index links
  both. If the convention is "move the whole file", that is a separate tidy-up.
