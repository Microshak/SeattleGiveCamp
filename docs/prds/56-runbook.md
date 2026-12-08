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
