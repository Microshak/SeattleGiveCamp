# PRD 53 · Data & backups — local dumps, and a read-only door for questions

| Status | Version | Depends on | Size |
|---|---|---|---|
| Ready | 1.0 | PRD 40. Independent. (read `00-BRIEF.md` first) | ~1 day |

**Goal.** Two things and nothing else: a button that dumps the local MongoDB and keeps the last three copies,
and a **read-only** MCP server plus skill so an assistant can answer questions about the data without being able
to change it.

---

## 2 · Context you need

- The database is a local MongoDB, database name `sgc`, **9 collections, 30 indexes**. It holds the only record
  that 3,613 organizations were contacted. It currently has **no copy on any other disk**.
- Backup policy, decided deliberately: **manual only** (no timer, no cron), **keep the last 3**, written to
  `/media/microshak/Data3/sgc-backups` which is a different physical disk. Command:
  `mongodump --gzip --db sgc --out <dir>`.
- **There is no restore in this console.** No restore button, no scratch database, no swap step. Restoring is a
  terminal action, by hand, with the database stopped. Do not build it.
- Query access must be **read-only at the database level**, not by prompt. Create a Mongo user `sgc_ro` with
  `read` on `sgc` only, and use its connection string for every non-app reader.
- Mockup: `redesign/data.html` — backup table, "how it runs" cards, a collection inventory, and the two query
  paths.

## 3 · In scope

**A. Backups**
- `sgc/backup.py` — `run_backup() -> BackupResult(path, size, seconds)`. Runs `mongodump` via `subprocess`,
  gzip on, into `sgc-backups/sgc-<YYYY-MM-DD-HHMM>.gz`, then prunes to the newest 3 (`keep=3`), deleting older
  files only. Never deletes the file it just wrote (guard against a clock skew making it oldest).
- `GET /settings/data` — the screen: stats (last backup, kept 3, on disk total), backup table, "How it runs"
  cards, collection inventory with real counts from `sgc.cli stats`.
- `POST /settings/data/backup` — runs a backup synchronously (it takes ~11 s for 214 MB) and redirects with the
  result; returns 409 if a backup is already running (simple file lock).
- The backup directory is configurable (`SGC_BACKUP_DIR`); the screen shows the configured path so it is never a
  mystery where the files are.

**B. Read-only query**
- `mcp/sgc-mongo/server.py` — a stdio MCP server exposing five tools: `list_collections`, `describe`, `find`
  (≤500 docs), `aggregate` (no `$out`, no `$merge`, ≤10 s), `count`.
- It connects with `SGC_RO_URI`; if that is unset it refuses to start with a message telling you to create the
  `sgc_ro` user. It must never read the app's own credentials.
- `python -m sgc.cli ro-user` — prints the exact `mongosh` commands to create `sgc_ro` (does not run them).
- `mcp/sgc-mongo/README.md` — how to register it in an MCP client, and the one-line reason it is read-only.
- `GET /settings/data` shows the MCP endpoint/config snippet in the "read-only door" panel, plus the two example
  questions from the mockup with the aggregation they run.
- Every query the MCP server executes is appended to a local log file (`~/.local/state/sgc-mcp/queries.log`)
  with shape, duration and row count.

## 4 · Out of scope

Scheduled backups, off-site/cloud copies, restore (explicitly), encryption of the archives, and any write tool
on the MCP server. Also out: building a skill inside this repo — the skill lives in StackShak; this PRD only
ships the server it calls.

## 5 · Data

Reads `sgc` (all collections, read-only). Writes `runs` for each backup. Writes nothing else.

## 6 · Build

1. `sgc/backup.py` + `tests/test_backup.py` (uses a fake `mongodump` script in a temp dir).
2. `app/routes/data.py`.
3. `app/templates/settings/data.html` + `partials/collection_inventory.html`.
4. `mcp/sgc-mongo/server.py`, `README.md`, `pyproject.toml` if the server needs its own deps.
5. `tests/test_mcp_readonly.py` — asserts the tool list has no write tool and that `$out`/`$merge` are rejected
   before hitting the database.

## 7 · Acceptance criteria

1. `POST /settings/data/backup` creates exactly one new archive and, when 3 already exist, deletes the oldest —
   the directory always ends with 3 files (assert on a temp dir with a fake dumper).
2. The guard holds: if the new file's mtime is the oldest (clock skew), it is not pruned.
3. A second backup started while one is running returns 409 and starts nothing.
4. The screen shows the configured backup path and the real size on disk.
5. `mongodump` not installed produces a readable message naming the binary, not a traceback.
6. The MCP server refuses to start without `SGC_RO_URI`, with a message that says how to create the user.
7. The MCP tool list contains exactly the five read tools and no write verb (test enumerates it).
8. `aggregate` rejects `$out` and `$merge` with a clear error, before sending anything to Mongo.
9. `find` caps at 500 documents and says so in the result metadata.
10. There is **no** restore endpoint, button or route anywhere (`grep -ri restore app/ mcp/` finds only the
    README sentence explaining why).
11. `pytest -q` passes with no MongoDB running.

## 8 · Verification

```bash
python3 -m pytest tests/test_backup.py tests/test_mcp_readonly.py -q
curl -s -X POST http://127.0.0.1:8100/settings/data/backup -o /dev/null -w '%{http_code}\n'
ls -1 "${SGC_BACKUP_DIR:-/media/microshak/Data3/sgc-backups}" | wc -l      # 3
grep -ri "restore to scratch\|restore button" app/ mcp/ || echo "no restore"
python3 mcp/sgc-mongo/server.py --list-tools
```

## 9 · Done means

Three archives on a second disk, produced by a button, pruned by a rule you can state in one sentence — and an
assistant that can answer questions about the data through a connection that physically cannot delete anything.

## Execution notes

Implemented 2026-12-08. Deviations, each with the reason:

- **Backup command.** The policy line says `mongodump --gzip --db sgc --out <dir>`, but §3 and §7 ask for one
  `sgc-<YYYY-MM-DD-HHMM>.gz` archive and a directory that ends with three *files*. `sgc/backup.py` runs
  `mongodump --gzip --db sgc --archive=<file>` — the same binary and gzip, in mongodump's single-archive form.
  A same-minute rerun appends `-2`, `-3` rather than overwriting, because minute-only names would otherwise make
  repeated presses collapse into one file and the three-file rule meaningless.
- **Retention order.** Pruning sorts by file mtime (the clock-skew criterion needs that), deletes only
  `sgc-*.gz`, and explicitly skips the path it just wrote when it lands in the tail. An `sgc-` file with a
  skewed old mtime therefore stays, and the directory can hold four files in that one case.
- **`runs` kind.** `sgc/enums.py` has no `backup` run kind and the kernel is frozen, so each backup writes a
  `report` run with `params.source = "settings/data"`, `params.archive`, and `bytes`/`seconds` in `counts` —
  the precedent PRD 52 set for integration passes. A later PRD that wants `kind: "backup"` needs an enum change
  plus `schema apply`.
- **Where the run row is written.** The route calls `record_backup_run()` after `run_backup()` returns, bounded
  to 0.75 s. A stopped database therefore cannot cost a backup: the archive is already on disk. When Mongo is
  down the table's "Took" column shows `—`; when it is up, it reads the recorded seconds.
- **Criterion 10 vs the mockup.** `redesign/data.html`'s Scope card uses the word "restore" four times, but
  criterion 10 allows it only in the MCP README. The card keeps its shape and says "writes back" / "putting
  data back"; `grep -ri restore app/ mcp/` now matches exactly one sentence in `mcp/sgc-mongo/README.md`.
- **Collection inventory.** The mockup lists `venues` and `messages`; the real nine collections in
  `sgc/schema.py` are `campaigns`, `organizations`, `people`, `outreach`, `suppressions`, `channels`, `forms`,
  `runs`, `settings`. The screen lists the real nine, index counts from `schema.py` (30 total), and live document
  counts from `sgc.schema.counts()` — the helper `sgc.cli stats` uses. A dash means MongoDB is unreachable, not
  that the collection is empty.
- **Pane labels and footer.** The mockup labels the MCP server "lives in StackShak"; §6 puts the server in this
  repo and the skill in StackShak, so the server chip says "read-only" and the skill footer points at StackShak.
  The mockup footer shows an HTTP catalog address (`127.0.0.1:8095`); this server is stdio, so the footer shows the
  command that lists its tools instead.
- **"Open folder".** Kept from the design but disabled: a browser page cannot open a local folder. The
  configured path is visible in "How it runs", the empty state and the archive row's title.
- **Example questions.** The mockup shows one; the PRD asks for two. The second ("How many messages went out,
  and how many bounced?") uses the same `aggregate` path. Neither example prints a result: the mockup's
  "141 of 224" is sample data and BRIEF rule 7 forbids inventing it. The mockup's Oregon filter reads a
  top-level `state`, but `sgc/schema.py` stores it at `address.state`; the screen uses `"address.state": "OR"`
  so the example actually runs against this database.
- **Verification environment.** `mongodump` is not installed on this machine, so §8's curl was exercised with a
  fake `mongodump` in a temporary `bin` (the PRD's own test strategy) and `SGC_MONGODB_URI` pointed at an
  unreachable loopback port. The route, redirect, retention and 500-with-message path are real; the bytes in
  the three archives are not a database dump. No live database was read.
