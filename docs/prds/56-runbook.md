# PRD 56 · Run it — services, logs and the daily loop

| Status | Version | Depends on | Size |
|---|---|---|---|
| Ready | 1.0 | PRD 40 (app exists), 46 (worker exists). (read `00-BRIEF.md` first) | ~half day |

**Goal.** The console starts on boot, survives a reboot, logs somewhere you can find, and has one command that
tells you whether everything is healthy. No containers, no orchestration.

---

## 2 · Context you need

- The app is `uvicorn app.main:app --host 127.0.0.1 --port 8100`. The sender is `python -m app.worker`. Neither
  needs root, neither binds a public interface.
- This is a single-user machine; systemd **user** units are the right size. Do not install anything system-wide.
- The MongoDB is a system service already; the console assumes it is up and must fail visibly if not.
- Three things can be down independently: the web app, the worker, and Mongo. The health command must name
  which one.

## 3 · In scope

- `deploy/sgc-web.service` and `deploy/sgc-worker.service` — systemd user units, `Restart=on-failure`,
  `WorkingDirectory=/home/microshak/Source/SeattleGiveCamp`, `EnvironmentFile` for non-secret config only.
- `deploy/install.sh` — copies the units to `~/.config/systemd/user/`, `systemctl --user daemon-reload`,
  `enable --now`, prints the log command. Idempotent; refuses to run as root.
- `deploy/README.md` — install, start, stop, logs, how to change the port, what to do when Mongo is down.
- `python -m sgc.cli doctor` — checks: Mongo ping, schema matches, app responding on 8100, worker heartbeat
  (`runs` row in the last 5 minutes), backup directory exists and has 3 files, disk space above 1 GB. Prints a
  table with `ok/warn/fail` per line and exits non-zero if any is `fail`.
- Worker heartbeat: the worker writes a `runs` row `kind="worker.heartbeat"` once a minute, so "is the worker
  alive" is a query and not a process check.
- `logs/` — the units log to the journal; `deploy/README.md` gives the exact `journalctl --user -u …` lines.
  Do not add file-based logging with rotation; the journal does that.

## 4 · Out of scope

Containers, reverse proxies, TLS, remote access, monitoring services, alerting, and any deployment to another
machine. This is one laptop.

## 5 · Data

`runs` (heartbeat rows). Nothing else.

## 6 · Build

1. `deploy/sgc-web.service`, `deploy/sgc-worker.service`.
2. `deploy/install.sh` (chmod +x).
3. `deploy/README.md`.
4. `sgc/cli.py` — `doctor` subcommand.
5. `app/worker.py` — heartbeat write.
6. `tests/test_doctor.py` — each check with a mocked probe, exit code behaviour.

## 7 · Acceptance criteria

1. `deploy/install.sh` run twice ends in the same state and does not duplicate units.
2. After install, `systemctl --user status sgc-web` is `active (running)` and `curl 127.0.0.1:8100` returns 200.
3. Killing the app process results in systemd restarting it within 5 seconds.
4. `python -m sgc.cli doctor` prints one line per check with a status, and exits 0 when all pass.
5. With Mongo stopped, doctor reports `fail` on the Mongo line, `warn` on the app line, and exits 1 — and says
   which command starts Mongo.
6. With the worker stopped for 2 minutes, doctor reports the worker as `fail` (heartbeat stale).
7. The units contain no secrets and no absolute paths outside the repo and `~`.
8. `journalctl --user -u sgc-web -n 20` shows request logs.

## 8 · Verification

```bash
bash deploy/install.sh
systemctl --user status sgc-web --no-pager | head -3
python3 -m sgc.cli doctor; echo "exit=$?"
sudo systemctl stop mongod && python3 -m sgc.cli doctor; echo "exit=$?"; sudo systemctl start mongod
```

## 9 · Done means

The laptop reboots, and the console and the sender come back without anyone logging in to start them — and one
command tells you what is broken and what to do about it.

---

## Execution notes

Implemented 2026-12-08. New: `deploy/sgc-web.service`, `deploy/sgc-worker.service`, `deploy/sgc.env`,
`deploy/install.sh` (executable), `deploy/README.md`, `tests/test_doctor.py`. Changed: `sgc/cli.py` (`doctor`),
`app/worker.py` (heartbeat), `sgc/enums.py` and `sgc/repo/runs.py` (the heartbeat run kind). `pytest` was run as
`.venv/bin/python -m pytest` because that is the only interpreter with pytest installed (environment note on
the task); the CLI was run as `.venv/bin/python -m sgc.cli`.

### Which criteria could be executed here, and which could not

`systemctl --user` fails in this build environment with `Failed to connect to bus: No data available` — there
is no user systemd session — and there is no local `mongod` (no binary, no unit) while `sudo` is broken
(`sudo: /etc/sudo.conf is owned by uid 65534, should be 0`). Criteria 2, 3 and 8 therefore could not be
exercised; they are **NOT EXECUTED** below, with the exact commands a human runs on the laptop. Criterion 5's
"Mongo stopped" was run against the throwaway MongoDB container that does exist here
(`docker stop sgc-verify-mongo` / `docker start sgc-verify-mongo`), not against a local `mongod` unit — the
same doctor code path, a different stop mechanism. Everything the doctor does is in `sgc/cli.py`; nothing in
it is aware of how Mongo was stopped.

| # | Criterion | State here |
|---|---|---|
| 1 | `install.sh` twice, same state, no duplicate units | PASS — temp `HOME` + `systemctl` shim, two runs byte-identical, two units |
| 2 | `systemctl --user status sgc-web` active, `curl` 200 | NOT EXECUTED — no user bus. `curl` itself verified (200 with `-L`) |
| 3 | kill the app, systemd restarts it in 5 s | NOT EXECUTED — no user bus. `Restart=on-failure`, `RestartSec=2` unit-tested |
| 4 | doctor prints one line per check, exits 0 when all pass | PASS — six `ok` lines, `exit=0` |
| 5 | Mongo stopped: mongo `fail`, app `warn`, exit 1, start command named | PASS against the container stand-in |
| 6 | worker stopped 2 min: worker `fail` | PASS — heartbeat loop stopped for 2 min → `fail`, `exit=1` |
| 7 | no secret, no absolute path outside repo/`~` in the units | PASS — static scan + three tests in `tests/test_doctor.py` |
| 8 | `journalctl --user -u sgc-web -n 20` shows request logs | NOT EXECUTED — "No entries": the unit never ran without a bus |

Exact commands for the three that need the real machine:

```bash
bash deploy/install.sh
systemctl --user status sgc-web --no-pager | head -3          # active (running)
curl -sL -o /dev/null -w '%{http_code}\n' 127.0.0.1:8100/     # 200
main_pid=$(systemctl --user show -p MainPID --value sgc-web); kill -9 "$main_pid"
sleep 5; systemctl --user status sgc-web --no-pager | head -3  # active (running), new MainPID
journalctl --user -u sgc-web -n 20 --no-pager                  # request lines
```

### Deviations, with reasons

1. **The worker's staleness threshold is 120 s, not §3's five minutes.** §3 defines the check as "`runs` row in
   the last 5 minutes"; §7.6 requires `fail` after the worker has been stopped for 2 minutes. A five-minute
   window is still green after two minutes of silence, so the two cannot both hold. The acceptance criterion
   is the one implemented: `WORKER_STALE_SECONDS = 120.0` in `sgc/cli.py`, with the conflict written next to
   it. Two missed beats of the one-a-minute heartbeat is `fail`; a worker that misses a single beat (60 s of
   silence plus jitter) still reads `ok`.
2. **`deploy/sgc-worker.service` runs `python -m app.worker --heartbeat`, not bare `python -m app.worker`.**
   The committed worker (PRD 46) refuses to send and exits 2 when it is not a dry run, so a unit running it
   would restart every two seconds and never beat. `--heartbeat` is the same module in liveness-only mode: it
   writes the `runs` row and never constructs a `Worker`, never claims, renders or sends. When a deliberate
   change passes a real sender, the flag comes off the unit and nothing else changes. `python -m app.worker`
   with no arguments still refuses and exits 2 (tested).
3. **`deploy/sgc.env` is a new file**, not in §6, because §3 requires an `EnvironmentFile` for non-secret config
   only. It contains `PYTHONUNBUFFERED=1` and nothing else: the MongoDB URI deliberately stays in the repo
   `.env`, which is untracked and is not "non-secret". Both units name the file with a leading `-`, so
   deleting it is harmless.
4. **Three additive kernel changes, no rewrite.** `worker.heartbeat` and `HEARTBEAT_RUN_KIND` were added to
   `sgc/enums.py` (the same additive pattern PRDs 47, 48, 51 and 54 used for their run kinds);
   `sgc/repo/runs.py` gained `record_heartbeat()` because the app writes only through repositories and a
   heartbeat must not be a `running` row left behind by a killed worker; `sgc/cli.py` gained `doctor` (§6). The
   units, `install.sh` and the README are new files.
   **This needs one `schema apply` on the real database** — the `runs` validator now lists the new kind.
5. **`install.sh` also refuses a checkout that is not `/home/microshak/Source/SeattleGiveCamp`** (the units
   hardcode that path, so an install from anywhere else would be dead on arrival) **and a missing venv**. Both
   refusals fire before anything is written. The PRD named only "refuses to run as root".
6. **`install.sh` can be tested without a user bus**, as the task allowed: it checks
   `systemctl --user show-environment` and exits with a clear message before copying anything, so a temporary
   `HOME` plus a `systemctl` shim on `PATH` exercises the whole install. It never touched this machine's real
   `~/.config/systemd/user`; the tests use `tmp_path` for both `HOME` and the shim.

### Things the next person will trip over

- **`curl 127.0.0.1:8100` returns 307, not 200.** The console's `/` is a redirect to `/volunteers` (PRD 40, by
  design). `curl -L 127.0.0.1:8100` returns 200. Criterion 2's "curl returns 200" needs the `-L`.
- **The live database is behind `sgc/schema.py`.** Running the §8 doctor command against the repo `.env`
  reports `schema fail` on seven collections: `campaigns`, `organizations`, `suppressions` and four more
  differ from the current schema, and `runs` is the one this PRD adds. Six predate PRD 56. Run
  `.venv/bin/python -m sgc.cli schema apply` once on the real machine; it is idempotent and only reconciles
  validators and indexes.
- **The worker service sends nothing.** There is no mailer in this console, by rule. Its journal shows the
  heartbeat loop, not outbound mail.
- **A reboot with nobody logged in needs `sudo loginctl enable-linger "$USER"` once.** User units otherwise
  start at login; `install.sh` cannot do it because it refuses to run as root by design.
- **The default backup directory (`/media/microshak/Data3/sgc-backups`) does not exist on this machine yet**,
  so the first doctor run on the laptop shows `warn backup ... does not exist yet`. That is deliberate: a new
  install has no archives, and empty is a state, not an error. `warn` never changes the exit code.
- **A port change is two edits**: `ExecStart=` in `deploy/sgc-web.service` and `SGC_PORT` for the doctor (which
  reads the same `SGC_HOST`/`SGC_PORT` variables the app does, defaulting to `127.0.0.1:8100`).
- **`doctor` never prints the URI.** The Mongo line shows the database name and server version only; pymongo's
  error text (host:port, refusal) is truncated to 140 characters. `sgc.config.redact` remains the only thing
  that formats a URI.
