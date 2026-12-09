# Run it — the console as two systemd user services

Two services, one laptop, no containers:

| Unit | What it runs | Port |
|---|---|---|
| `sgc-web.service` | `uvicorn app.main:app --host 127.0.0.1 --port 8100` — the console | 8100, loopback only |
| `sgc-worker.service` | `python -m app.worker --heartbeat` — the sender's liveness loop | none |

Both are **systemd user** units: they run as you, install nothing system-wide, and log to the journal.
Neither needs root. The console binds `127.0.0.1` only and has no authentication, by design.

> **The worker never sends in this build.** There is no mailer in the console. The worker writes one
> `runs` row a minute (`kind=worker.heartbeat`) so "is it alive?" is a query, and it never claims,
> renders or sends anything. `python -m app.worker` without `--heartbeat` still refuses and exits 2.

---

## Install

```bash
cd /home/microshak/Source/SeattleGiveCamp

# once, if the repo has no venv yet
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt

bash deploy/install.sh
```

`install.sh` copies `deploy/sgc-web.service` and `deploy/sgc-worker.service` into
`~/.config/systemd/user/`, runs `systemctl --user daemon-reload`, then
`systemctl --user enable --now sgc-web.service sgc-worker.service`, and prints the log and health
commands. It is safe to run twice: the same two files are overwritten and no unit is duplicated.

It refuses, before writing anything, when:

- it is run as root (these are user units; run it as yourself),
- `$REPO_DIR/.venv/bin/python` is missing (create the venv first),
- the checkout is somewhere other than `/home/microshak/Source/SeattleGiveCamp`, the path the units
  hardcode,
- `systemctl` is missing or `systemctl --user` cannot reach the user bus (no logind session: cron, a
  bare container). Run it from a normal login.

**One-time schema change from this PRD.** The heartbeat adds the run kind `worker.heartbeat`, which
is validated by `sgc/schema.py`. On a database that already exists, apply it once:

```bash
.venv/bin/python -m sgc.cli schema apply     # idempotent; prints "updated: runs"
```

Until you do, `doctor` reports the `schema` line as `fail`, because the stored validator still rejects
the new kind.

### Start on boot without logging in

A user unit starts when you log in. To have the console come back after a reboot with nobody at the
keyboard, enable lingering **once** — this is the one root command in this document, run it yourself:

```bash
sudo loginctl enable-linger "$USER"
```

Without it, the units start at your next login. `install.sh` does not and cannot do this.

---

## Start, stop, status

```bash
systemctl --user status  sgc-web --no-pager
systemctl --user status  sgc-worker --no-pager

systemctl --user stop    sgc-web sgc-worker
systemctl --user start   sgc-web sgc-worker
systemctl --user restart sgc-web

# stop starting at login (does not delete the installed units)
systemctl --user disable --now sgc-web sgc-worker
```

If `status` says `active (running)` the service is up; `Restart=on-failure` with `RestartSec=2`
means a crashed process is back within ~2 seconds.

---

## Logs

The journal is the log file — there is no file logging and no rotation to manage. Every request line
from uvicorn is in `sgc-web`'s journal.

```bash
journalctl --user -u sgc-web -n 20 --no-pager
journalctl --user -u sgc-web -f
journalctl --user -u sgc-web --since "10 min ago"

journalctl --user -u sgc-worker -n 20 --no-pager
journalctl --user -u sgc-worker -f
```

The repository's `logs/` directory belongs to older tooling (browser runs, campaign exports) and is
not written by these units.

---

## Health: one command

```bash
.venv/bin/python -m sgc.cli doctor; echo "exit=$?"
```

Six lines, one per check, each starting with `ok`, `warn` or `fail`:

```
ok    mongo   connected to sgc (server 8.0.0)
ok    schema  11 collections match sgc/schema.py
ok    app     http://127.0.0.1:8100/ answered 200 in 41 ms
ok    worker  last heartbeat 12s ago
warn  backup  1 of 3 archive(s) in /media/microshak/Data3/sgc-backups; the first backup creates them
ok    disk    18.2 GB free on /home/microshak/Source/SeattleGiveCamp
```

| Line | `ok` when | Otherwise |
|---|---|---|
| `mongo` | MongoDB answers `buildInfo` and lists the database | `fail` — the line names the command that starts it: `sudo systemctl start mongod` |
| `schema` | every collection, index and validator matches `sgc/schema.py` | `fail` — run `.venv/bin/python -m sgc.cli schema apply`; `warn` when Mongo is down and nothing could be checked |
| `app` | `http://127.0.0.1:8100/` answers `200` (after its redirect to `/volunteers`) | `warn` when the process answers but the page is degraded — almost always Mongo; `fail` when nothing is listening: `systemctl --user start sgc-web` |
| `worker` | the newest `runs` row with `kind=worker.heartbeat` is under 120 s old | `fail` — the worker writes one a minute, so two missed beats is a stopped worker: `systemctl --user status sgc-worker`. `warn` while Mongo is down (the row cannot be read, so its age proves nothing) |
| `backup` | the configured backup directory holds the 3 retained archives | `warn` — a new install has none yet; the **Data & backups** screen creates the directory with the first backup |
| `disk` | at least 1 GiB free on the filesystem that holds the repo | `fail` — free space before the console or mongod stops writing |

Exit code: `0` when nothing is `fail`, `1` when at least one check is `fail`. A `warn` never changes
the exit code — it is a thing to look at, not a broken machine.

`doctor` never prints the MongoDB URI, a password or any credential; `sgc.config.redact` is the only
thing that would format one.

The port and host come from the same variables the app uses: `SGC_PORT` (default `8100`) and `SGC_HOST`
(default `127.0.0.1`). The bind is loopback whatever they say.

---

## When Mongo is down

The console assumes MongoDB is running and fails visibly when it is not. The web process stays up —
its pages return 500 — and the worker keeps looping but cannot write its heartbeat.

```bash
sudo systemctl status mongod
sudo systemctl start mongod
journalctl -u mongod -n 50 --no-pager
```

What `doctor` shows while Mongo is stopped, and why:

```
fail  mongo   ... — start it with: sudo systemctl start mongod
warn  schema  not checked: MongoDB is down
warn  app     http://127.0.0.1:8100/ answered 500 ... (usually MongoDB)
warn  worker  not checked: MongoDB is down
ok    backup  3 archive(s) in ...
ok    disk    ...
exit=1
```

After Mongo returns, reload a page; if pages still 500, `systemctl --user restart sgc-web`.

If `doctor` says the URI cannot be resolved, the connection string lives in the repo `.env`
(untracked, read-only — never copy it into another file or a chat).

---

## Change the port

1. Edit `ExecStart=` in `deploy/sgc-web.service`: `--port 8100` → `--port 8200`.
2. Reinstall and restart:

   ```bash
   bash deploy/install.sh
   systemctl --user restart sgc-web
   ```

3. Tell `doctor` where to look:

   ```bash
   SGC_PORT=8200 .venv/bin/python -m sgc.cli doctor
   ```

Keep `--host 127.0.0.1`. The console is loopback-only and rejects a non-loopback `Host` header.

---

## After editing a unit

`enable --now` does not restart a service whose unit file changed. Always:

```bash
bash deploy/install.sh                                  # copies the files
systemctl --user daemon-reload
systemctl --user restart sgc-web sgc-worker
journalctl --user -u sgc-web -n 20 --no-pager            # confirm it came back
```

`systemd-analyze verify ~/.config/systemd/user/sgc-web.service` checks a unit for syntax mistakes.

---

## Uninstall

```bash
systemctl --user disable --now sgc-web sgc-worker
rm ~/.config/systemd/user/sgc-web.service ~/.config/systemd/user/sgc-worker.service
systemctl --user daemon-reload
```

That removes the services only. The database, the repo `.env` and the backup archives are untouched.

---

## If a unit will not start

`journalctl --user -u sgc-web -n 50 --no-pager` says why. The usual causes:

- `WorkingDirectory=...: No such file or directory` — the checkout moved; the units hardcode
  `/home/microshak/Source/SeattleGiveCamp`, and `install.sh` refuses to install from anywhere else.
- `Failed to locate executable` — the venv is missing or was rebuilt at another path.
- `Address already in use` — something else owns 8100: `ss -ltnp | grep 8100`.
- Pages answer 500 but the process is up — Mongo is down; see above.
- `Failed to connect to bus` when running `systemctl --user` — no user session; run it from your
  login, not from cron or a container.

---

## Two things the units deliberately do not do

- **No network ordering.** `network-online.target` is a *system* target and does not exist in the user
  manager, so these units do not order on it. The web app binds loopback without touching Mongo at
  import, and the worker retries its heartbeat every minute, so a boot-time gap shows up as `doctor`
  lines (`warn`/`fail`), never as a service that refused to start.
- **No file logging.** `StandardOutput=journal` is all there is; rotation, retention and timestamps are
  the journal's job. `journalctl --user -u sgc-web` is the log file.
