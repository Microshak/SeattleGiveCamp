"""PRD 56 · the runbook: `doctor`, the worker heartbeat, the units and install.sh.

Every test here is offline.  The MongoDB probes are replaced by fakes, the web
probe by an ``httpx.get`` stub, and ``install.sh`` runs against a throwaway
``HOME`` with a ``systemctl`` shim on PATH — never against this machine's real
``~/.config/systemd/user`` and never against a live database.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from app import worker
from sgc import cli
from sgc.config import REPO_ROOT
from sgc.enums import HEARTBEAT_RUN_KIND
from sgc.repo import runs as runs_repo

DEPLOY = REPO_ROOT / "deploy"
UNITS = ("sgc-web.service", "sgc-worker.service")
INSTALL = DEPLOY / "install.sh"
BASH = shutil.which("bash")
needs_bash = pytest.mark.skipif(
    BASH is None, reason="install.sh is a bash script"
)


# ---------------------------------------------------------------------------
# Test doubles
# ---------------------------------------------------------------------------


class FakeRuns:
    """The two ``runs`` operations the heartbeat writer and the doctor use."""

    def __init__(self) -> None:
        self.rows: list[dict] = []

    def insert_one(self, doc):
        self.rows.append(dict(doc))
        return SimpleNamespace(inserted_id=len(self.rows))

    def find_one(self, query, sort=None):
        matches = [row for row in self.rows if row.get("kind") == query.get("kind")]
        if not matches:
            return None
        matches.sort(key=lambda row: row["started_at"], reverse=True)
        return dict(matches[0])


@pytest.fixture()
def fake_runs(monkeypatch):
    """Point ``sgc.repo.runs`` at an in-memory collection; no connection opens."""
    fake = FakeRuns()
    monkeypatch.setattr(runs_repo, "_coll", lambda: fake)
    return fake


@pytest.fixture()
def beat_at():
    return datetime(2026, 12, 8, 10, 0, tzinfo=timezone.utc)


# ---------------------------------------------------------------------------
# The six checks, each with a mocked probe
# ---------------------------------------------------------------------------


def test_mongo_ok_names_the_database_and_version(monkeypatch):
    monkeypatch.setattr(cli, "get_client", lambda **kwargs: None)
    monkeypatch.setattr(
        cli,
        "ping",
        lambda: {"ok": True, "db": "sgc", "version": "8.0.4", "error": None},
    )
    line = cli._doctor_mongo()
    assert line.status == cli.DOCTOR_OK
    assert line.name == "mongo"
    assert "sgc" in line.detail and "8.0.4" in line.detail


def test_mongo_down_fails_and_names_the_start_command(monkeypatch):
    monkeypatch.setattr(cli, "get_client", lambda **kwargs: None)
    monkeypatch.setattr(
        cli,
        "ping",
        lambda: {"ok": False, "db": "sgc", "version": "", "error": "ServerSelectionTimeoutError: refused"},
    )
    line = cli._doctor_mongo()
    assert line.status == cli.DOCTOR_FAIL
    assert "sudo systemctl start mongod" in line.detail
    assert "ServerSelectionTimeoutError" in line.detail


def test_schema_ok(monkeypatch):
    monkeypatch.setattr(cli, "get_db", lambda: object())
    monkeypatch.setattr(
        cli,
        "check",
        lambda db: SimpleNamespace(ok=True, collections={str(i): {} for i in range(11)}, problems=[]),
    )
    line = cli._doctor_schema(mongo_ok=True)
    assert line.status == cli.DOCTOR_OK
    assert "11 collections match" in line.detail


def test_schema_mismatch_fails_and_names_schema_apply(monkeypatch):
    monkeypatch.setattr(cli, "get_db", lambda: object())
    monkeypatch.setattr(
        cli,
        "check",
        lambda db: SimpleNamespace(
            ok=False, collections={}, problems=["runs: validator differs from schema.py"]
        ),
    )
    line = cli._doctor_schema(mongo_ok=True)
    assert line.status == cli.DOCTOR_FAIL
    assert "runs: validator differs" in line.detail
    assert "python -m sgc.cli schema apply" in line.detail


def test_schema_is_warn_not_fail_while_mongo_is_down(monkeypatch):
    def explode():
        raise AssertionError("schema must not be read while Mongo is down")

    monkeypatch.setattr(cli, "get_db", explode)
    line = cli._doctor_schema(mongo_ok=False)
    assert line.status == cli.DOCTOR_WARN
    assert line.detail == "not checked: MongoDB is down"


def test_app_answering_is_ok(monkeypatch):
    monkeypatch.setattr(
        httpx, "get", lambda *a, **k: SimpleNamespace(status_code=200)
    )
    line = cli._doctor_app("http://127.0.0.1:8100/")
    assert line.status == cli.DOCTOR_OK
    assert "answered 200" in line.detail


def test_app_absent_is_fail(monkeypatch):
    def refused(*args, **kwargs):
        raise httpx.ConnectError("Connection refused")

    monkeypatch.setattr(httpx, "get", refused)
    line = cli._doctor_app("http://127.0.0.1:8100/")
    assert line.status == cli.DOCTOR_FAIL
    assert "nothing is listening" in line.detail
    assert "systemctl --user start sgc-web" in line.detail


def test_app_answer_while_mongo_is_down_is_warn(monkeypatch):
    monkeypatch.setattr(
        httpx, "get", lambda *a, **k: SimpleNamespace(status_code=500)
    )
    line = cli._doctor_app("http://127.0.0.1:8100/")
    assert line.status == cli.DOCTOR_WARN
    assert "500" in line.detail
    assert "journalctl --user -u sgc-web" in line.detail


def test_app_slow_answer_is_warn_not_fail(monkeypatch):
    def slow(*args, **kwargs):
        raise httpx.ReadTimeout("timed out")

    monkeypatch.setattr(httpx, "get", slow)
    line = cli._doctor_app("http://127.0.0.1:8100/")
    assert line.status == cli.DOCTOR_WARN
    assert "did not answer" in line.detail


def test_app_probe_with_a_bad_url_still_returns_a_line(monkeypatch):
    def bad(*args, **kwargs):
        raise ValueError("bad port")

    monkeypatch.setattr(httpx, "get", bad)
    line = cli._doctor_app("http://127.0.0.1:not-a-port/")
    assert line.status == cli.DOCTOR_FAIL
    assert line.name == "app"
    assert "probe failed" in line.detail


def test_worker_fresh_heartbeat_is_ok(fake_runs, beat_at):
    worker.write_heartbeat(now=beat_at)
    line = cli._doctor_worker(True, now=beat_at + timedelta(seconds=45))
    assert line.status == cli.DOCTOR_OK
    assert line.detail == "last heartbeat 45s ago"


def test_worker_stopped_two_minutes_is_fail(fake_runs, beat_at):
    """Criterion 6: the worker stopped for 2 minutes must read as `fail`."""
    worker.write_heartbeat(now=beat_at)
    line = cli._doctor_worker(True, now=beat_at + timedelta(minutes=2))
    assert line.status == cli.DOCTOR_FAIL
    assert "stale after 120s" in line.detail
    assert "systemctl --user status sgc-worker" in line.detail


def test_worker_with_no_heartbeat_yet_is_fail(fake_runs, beat_at):
    line = cli._doctor_worker(True, now=beat_at)
    assert line.status == cli.DOCTOR_FAIL
    assert "no worker.heartbeat row yet" in line.detail


def test_worker_is_warn_while_mongo_is_down(fake_runs, beat_at):
    line = cli._doctor_worker(False, now=beat_at)
    assert line.status == cli.DOCTOR_WARN
    assert line.detail == "not checked: MongoDB is down"


def test_worker_treats_a_naive_heartbeat_as_utc(fake_runs, beat_at):
    fake_runs.rows.append(
        {"kind": HEARTBEAT_RUN_KIND, "started_at": datetime(2026, 12, 8, 10, 0)}
    )
    line = cli._doctor_worker(True, now=beat_at + timedelta(seconds=10))
    assert line.status == cli.DOCTOR_OK
    assert "10s ago" in line.detail


def test_backup_directory_missing_is_warn(tmp_path, monkeypatch):
    missing = tmp_path / "not-yet"
    monkeypatch.setattr(cli.backup_lib, "backup_dir", lambda: missing)
    line = cli._doctor_backup()
    assert line.status == cli.DOCTOR_WARN
    assert "does not exist yet" in line.detail


def test_backup_three_archives_is_ok(tmp_path, monkeypatch):
    directory = tmp_path / "sgc-backups"
    directory.mkdir()
    for name in (
        "sgc-2026-12-01-1000.gz",
        "sgc-2026-12-02-1000.gz",
        "sgc-2026-12-03-1000.gz",
    ):
        (directory / name).write_bytes(b"x" * 64)
    monkeypatch.setattr(cli.backup_lib, "backup_dir", lambda: directory)
    line = cli._doctor_backup()
    assert line.status == cli.DOCTOR_OK
    assert "3 archive(s)" in line.detail
    assert "sgc-2026-12-03-1000.gz" in line.detail


def test_backup_fewer_than_three_is_warn(tmp_path, monkeypatch):
    directory = tmp_path / "sgc-backups"
    directory.mkdir()
    (directory / "sgc-2026-12-03-1000.gz").write_bytes(b"x")
    monkeypatch.setattr(cli.backup_lib, "backup_dir", lambda: directory)
    line = cli._doctor_backup()
    assert line.status == cli.DOCTOR_WARN
    assert "1 of 3 archive(s)" in line.detail


def test_disk_below_the_floor_is_fail(tmp_path):
    line = cli._doctor_disk(path=tmp_path, minimum=10**18)
    assert line.status == cli.DOCTOR_FAIL
    assert "free space" in line.detail


def test_disk_above_the_floor_is_ok(tmp_path):
    line = cli._doctor_disk(path=tmp_path, minimum=1)
    assert line.status == cli.DOCTOR_OK
    assert "free on" in line.detail


# ---------------------------------------------------------------------------
# The command: six lines, and the exit code
# ---------------------------------------------------------------------------


def _line(name: str, status: str = cli.DOCTOR_OK) -> cli.DoctorLine:
    return cli.DoctorLine(name=name, status=status, detail=f"{name} detail")


def test_doctor_lines_runs_the_six_checks_in_order(monkeypatch):
    monkeypatch.setattr(cli, "_doctor_mongo", lambda: _line("mongo"))
    monkeypatch.setattr(cli, "_doctor_schema", lambda ok: _line("schema"))
    monkeypatch.setattr(cli, "_doctor_app", lambda: _line("app"))
    monkeypatch.setattr(cli, "_doctor_worker", lambda ok: _line("worker"))
    monkeypatch.setattr(cli, "_doctor_backup", lambda: _line("backup"))
    monkeypatch.setattr(cli, "_doctor_disk", lambda: _line("disk"))
    assert [line.name for line in cli.doctor_lines()] == [
        "mongo",
        "schema",
        "app",
        "worker",
        "backup",
        "disk",
    ]


def test_doctor_prints_one_line_per_check_and_exits_zero(monkeypatch, capsys):
    monkeypatch.setattr(
        cli,
        "doctor_lines",
        lambda: [_line(name) for name in ("mongo", "schema", "app", "worker", "backup", "disk")],
    )
    assert cli.main(["doctor"]) == 0
    lines = capsys.readouterr().out.strip().splitlines()
    assert len(lines) == 6
    for line in lines:
        assert re.match(r"^(ok|warn|fail)\s+\S+\s+\S", line), line


def test_doctor_exits_one_when_any_check_fails(monkeypatch, capsys):
    monkeypatch.setattr(
        cli,
        "doctor_lines",
        lambda: [
            _line("mongo", cli.DOCTOR_FAIL),
            _line("schema"),
            _line("app", cli.DOCTOR_WARN),
            _line("worker"),
            _line("backup"),
            _line("disk"),
        ],
    )
    assert cli.main(["doctor"]) == 1
    out = capsys.readouterr().out
    assert "fail  mongo" in out
    assert "warn  app" in out


def test_doctor_warn_only_still_exits_zero(monkeypatch, capsys):
    monkeypatch.setattr(
        cli,
        "doctor_lines",
        lambda: [_line(name, cli.DOCTOR_WARN) for name in ("mongo", "schema", "app", "worker", "backup", "disk")],
    )
    assert cli.main(["doctor"]) == 0
    assert capsys.readouterr().out.count("warn") == 6


def test_doctor_web_url_follows_the_app_settings_variables(monkeypatch, tmp_path):
    # No deploy env file and no variables: the historical default.
    monkeypatch.setattr(cli, "DEPLOY_ENV_PATH", tmp_path / "absent.env")
    monkeypatch.delenv("SGC_HOST", raising=False)
    monkeypatch.delenv("SGC_PORT", raising=False)
    assert cli._doctor_web_url() == "http://127.0.0.1:8100/"

    # deploy/service.conf names the port behind the TLS edge; doctor follows it, so a
    # service on 8101 is not reported as a dead app on 8100.
    env_file = tmp_path / "sgc.env"
    env_file.write_text("# comment\nSGC_PORT=8101\nSGC_TLS_BIND=0.0.0.0\n", encoding="utf-8")
    monkeypatch.setattr(cli, "DEPLOY_ENV_PATH", env_file)
    assert cli._doctor_web_url() == "http://127.0.0.1:8101/"

    # A real environment variable always wins over the file.
    monkeypatch.setenv("SGC_HOST", "localhost")
    monkeypatch.setenv("SGC_PORT", "8200")
    assert cli._doctor_web_url() == "http://localhost:8200/"


# ---------------------------------------------------------------------------
# The worker's heartbeat (writer and reader agree)
# ---------------------------------------------------------------------------


def test_worker_once_heartbeat_writes_one_finished_row(fake_runs, capsys):
    assert worker.main(["--heartbeat", "--once"]) == 0
    assert len(fake_runs.rows) == 1
    row = fake_runs.rows[0]
    assert row["kind"] == HEARTBEAT_RUN_KIND == "worker.heartbeat"
    assert row["status"] == "ok"
    assert row["started_at"] == row["finished_at"]
    assert "heartbeat written: worker.heartbeat" in capsys.readouterr().out


def test_worker_without_a_sender_still_refuses_to_send(capsys):
    assert worker.main([]) == 2
    assert "Refusing to send" in capsys.readouterr().err


def test_heartbeat_forever_beats_and_survives_a_database_blink(capsys):
    beats: list = []
    sleeps: list = []

    def beat(*, now=None):
        beats.append(now)
        if len(beats) == 1:
            raise RuntimeError("MongoDB is down")

    class Stop(Exception):
        pass

    def sleep(seconds):
        sleeps.append(seconds)
        if len(sleeps) == 2:
            raise Stop

    with pytest.raises(Stop):
        worker.heartbeat_forever(interval=60.0, beat=beat, sleep=sleep)

    assert len(beats) == 2
    assert sleeps == [60.0, 60.0]
    assert "worker heartbeat failed: MongoDB is down" in capsys.readouterr().err


# ---------------------------------------------------------------------------
# Criterion 7: the units carry no secret and no absolute path outside the
# repository or the user's home
# ---------------------------------------------------------------------------

SECRET_PATTERNS = re.compile(
    r"(mongodb(\+srv)?://|password|passwd|secret|api[_-]?key|token|BEGIN [A-Z ]*PRIVATE KEY)",
    re.IGNORECASE,
)


def _settings_lines(text: str) -> str:
    """The file's settings, without the comments that explain them."""
    return "\n".join(
        line for line in text.splitlines() if line.strip() and not line.strip().startswith("#")
    )


def _absolute_paths(text: str) -> list[str]:
    found = []
    for token in re.split(r"[\s=]+", text):
        token = token.strip().lstrip("-")
        if not token:
            continue
        if token.startswith("file://"):
            token = token[len("file://") :]
        if token.startswith("/"):
            found.append(token)
    return found


@pytest.mark.parametrize("name", UNITS)
def test_unit_has_no_secret(name):
    text = _settings_lines((DEPLOY / name).read_text(encoding="utf-8"))
    hits = SECRET_PATTERNS.findall(text)
    assert not hits, f"{name} contains something that looks like a secret: {hits}"


def test_env_file_has_no_secret():
    text = _settings_lines((DEPLOY / "service.conf").read_text(encoding="utf-8"))
    assert not SECRET_PATTERNS.findall(text)


@pytest.mark.parametrize("name", UNITS)
def test_unit_absolute_paths_stay_inside_the_repo_or_home(name):
    text = (DEPLOY / name).read_text(encoding="utf-8")
    allowed = (str(REPO_ROOT), str(Path.home()))
    for path in _absolute_paths(text):
        assert path.startswith(allowed), f"{name}: {path} is outside the repo and ~"


@pytest.mark.parametrize("name", UNITS)
def test_unit_wiring(name):
    text = (DEPLOY / name).read_text(encoding="utf-8")
    assert "WorkingDirectory=/home/microshak/Source/SeattleGiveCamp" in text
    assert "EnvironmentFile=-/home/microshak/Source/SeattleGiveCamp/deploy/service.conf" in text
    assert "Restart=on-failure" in text
    assert "RestartSec=2" in text
    assert "ExecStart=/home/microshak/Source/SeattleGiveCamp/.venv/bin/python" in text


# ---------------------------------------------------------------------------
# install.sh: idempotent, no root, no user bus required to test
# ---------------------------------------------------------------------------

SYSTEMCTL_SHIM = """\
#!/bin/sh
printf '%s\\n' "$*" >> "$SYSTEMCTL_LOG"
case "$*" in
  "--user show-environment")
    {bus}
    ;;
  *)
    exit 0
    ;;
esac
"""


def _shim_directory(tmp_path: Path, *, bus: bool = True) -> Path:
    shim = tmp_path / "bin"
    shim.mkdir()
    script = shim / "systemctl"
    script.write_text(
        SYSTEMCTL_SHIM.format(bus="echo LANG=C.UTF-8; exit 0" if bus else "exit 1"),
        encoding="utf-8",
    )
    script.chmod(0o755)
    return shim


def _run_install(
    shim: Path, home: Path, log: Path, *, extra: dict[str, str] | None = None
) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env.pop("XDG_CONFIG_HOME", None)
    env["HOME"] = str(home)
    env["PATH"] = f"{shim}{os.pathsep}{env.get('PATH', '')}"
    env["SYSTEMCTL_LOG"] = str(log)
    env.update(extra or {})
    return subprocess.run(
        [BASH, str(INSTALL)],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )


def _snapshot(directory: Path) -> dict[str, str]:
    files = {}
    for path in sorted(directory.rglob("*")):
        if path.is_file():
            files[str(path.relative_to(directory))] = hashlib.sha256(
                path.read_bytes()
            ).hexdigest()
    return files


@needs_bash
def test_install_sh_is_executable():
    assert INSTALL.is_file()
    assert os.access(INSTALL, os.X_OK)


@needs_bash
def test_install_sh_twice_ends_in_the_same_state(tmp_path):
    shim = _shim_directory(tmp_path)
    home = tmp_path / "home"
    home.mkdir()
    log = tmp_path / "systemctl.log"

    first = _run_install(shim, home, log)
    assert first.returncode == 0, first.stderr
    before = _snapshot(home)
    assert set(before) == {
        ".config/systemd/user/sgc-web.service",
        ".config/systemd/user/sgc-worker.service",
        ".config/systemd/user/sgc-tls.service",
    }

    second = _run_install(shim, home, log)
    assert second.returncode == 0, second.stderr
    after = _snapshot(home)

    assert before == after
    assert len(after) == 3  # three units, never a duplicate
    calls = log.read_text(encoding="utf-8").splitlines()
    assert calls.count("--user daemon-reload") == 2
    assert calls.count(
        "--user enable --now sgc-web.service sgc-worker.service sgc-tls.service"
    ) == 2


@needs_bash
def test_install_sh_refuses_to_run_as_root(tmp_path):
    shim = _shim_directory(tmp_path)
    fake_id = shim / "id"
    fake_id.write_text('#!/bin/sh\n[ "$1" = "-u" ] && { echo 0; exit 0; }\nexec /usr/bin/id "$@"\n')
    fake_id.chmod(0o755)
    home = tmp_path / "home"
    home.mkdir()

    result = _run_install(shim, home, tmp_path / "systemctl.log")

    assert result.returncode == 1
    assert "refusing to run as root" in result.stderr
    assert not (home / ".config").exists()


@needs_bash
def test_install_sh_refuses_without_a_user_bus(tmp_path):
    shim = _shim_directory(tmp_path, bus=False)
    home = tmp_path / "home"
    home.mkdir()

    result = _run_install(shim, home, tmp_path / "systemctl.log")

    assert result.returncode == 1
    assert "no systemd user session" in result.stderr
    assert not (home / ".config").exists()
