"""PRD 53 · manual backups: one button, three files, a lock and an audit row.

Every test is offline.  ``mongodump`` is replaced by a small ``sh`` script in a
temporary ``bin`` directory; MongoDB is pointed at an unreachable loopback port
so a test can never read a live database or the network.
"""

from __future__ import annotations

import os
import re
import threading
import time
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from sgc import backup, cli
from sgc.db import reset_client

FAKE_MONGODUMP = """\
#!/bin/sh
out=""
for arg in "$@"; do
  case "$arg" in
    --archive=*) out="${arg#--archive=}" ;;
  esac
done
if [ -z "$out" ]; then
  echo "fake mongodump: no --archive argument" >&2
  exit 9
fi
if [ -n "$FAKE_MONGODUMP_SLEEP" ]; then
  sleep "$FAKE_MONGODUMP_SLEEP"
fi
if [ -n "$FAKE_MONGODUMP_EXIT" ]; then
  echo "fake mongodump: requested failure" >&2
  exit "$FAKE_MONGODUMP_EXIT"
fi
printf 'fake gzipped mongodump archive\\n' > "$out"
if [ -n "$FAKE_MONGODUMP_MTIME" ]; then
  touch -d "@$FAKE_MONGODUMP_MTIME" "$out"
fi
"""


@pytest.fixture()
def backup_env(tmp_path, monkeypatch):
    """A temp backup directory and a fake ``mongodump`` first on PATH."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake = bin_dir / "mongodump"
    fake.write_text(FAKE_MONGODUMP, encoding="utf-8")
    fake.chmod(0o755)
    directory = tmp_path / "sgc-backups"
    monkeypatch.setenv("SGC_BACKUP_DIR", str(directory))
    monkeypatch.setenv(
        "PATH", f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}"
    )
    return SimpleNamespace(bin=bin_dir, directory=directory)


@pytest.fixture()
def client(backup_env, monkeypatch):
    monkeypatch.setenv("SGC_ENV", "test")
    monkeypatch.setenv("SGC_MONGODB_URI", "mongodb://127.0.0.1:1/")
    monkeypatch.setenv("SGC_DB_NAME", "sgc_test")
    reset_client()
    with TestClient(create_app()) as test_client:
        yield test_client
    reset_client()


def write_archive(directory: Path, name: str, *, size: int = 128, mtime=None) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    path.write_bytes(b"x" * size)
    if mtime is not None:
        os.utime(path, (mtime, mtime))
    return path


def archive_names(directory: Path) -> list[str]:
    return [item.name for item in backup.list_backups(directory)]


# ---------------------------------------------------------------------------
# sgc.backup
# ---------------------------------------------------------------------------


def test_run_backup_creates_exactly_one_named_archive(backup_env):
    result = backup.run_backup(now=datetime(2026, 12, 8, 10, 42))
    assert result.path == backup_env.directory / "sgc-2026-12-08-1042.gz"
    assert result.path.is_file()
    assert result.size == result.path.stat().st_size > 0
    assert result.seconds >= 0
    assert archive_names(backup_env.directory) == ["sgc-2026-12-08-1042.gz"]


def test_retention_deletes_the_oldest_of_four(backup_env):
    directory = backup_env.directory
    for index, name in enumerate(
        (
            "sgc-2026-12-01-1000.gz",
            "sgc-2026-12-02-1000.gz",
            "sgc-2026-12-03-1000.gz",
        )
    ):
        write_archive(directory, name, mtime=100 + index)

    result = backup.run_backup(now=datetime(2026, 12, 8, 10, 42))

    names = archive_names(directory)
    assert len(names) == 3
    assert result.path.name in names
    assert "sgc-2026-12-01-1000.gz" not in names
    assert "sgc-2026-12-02-1000.gz" in names
    assert "sgc-2026-12-03-1000.gz" in names


def test_new_archive_with_a_skewed_old_mtime_is_never_pruned(
    backup_env, monkeypatch
):
    directory = backup_env.directory
    for index, name in enumerate(
        (
            "sgc-2026-12-01-1000.gz",
            "sgc-2026-12-02-1000.gz",
            "sgc-2026-12-03-1000.gz",
        )
    ):
        write_archive(directory, name, mtime=100 + index)
    monkeypatch.setenv("FAKE_MONGODUMP_MTIME", "1")

    result = backup.run_backup(now=datetime(2026, 12, 8, 10, 42))

    names = archive_names(directory)
    assert result.path.is_file()
    assert result.path.name in names
    assert len(names) == 4
    # The three pre-existing archives are all newer than the clock-skewed file.
    assert "sgc-2026-12-01-1000.gz" in names


def test_same_minute_rerun_gets_a_suffix_instead_of_overwriting(backup_env):
    first = backup.run_backup(now=datetime(2026, 12, 8, 10, 42))
    second = backup.run_backup(now=datetime(2026, 12, 8, 10, 42))

    assert first.path != second.path
    assert first.path.name == "sgc-2026-12-08-1042.gz"
    assert second.path.name == "sgc-2026-12-08-1042-2.gz"
    assert first.path.is_file() and second.path.is_file()
    assert len(archive_names(backup_env.directory)) == 2


def test_missing_mongodump_names_the_binary_and_keeps_nothing(
    tmp_path, monkeypatch
):
    empty = tmp_path / "empty-bin"
    empty.mkdir()
    directory = tmp_path / "backups"
    monkeypatch.setenv("SGC_BACKUP_DIR", str(directory))
    monkeypatch.setenv("PATH", str(empty))

    with pytest.raises(backup.BackupError) as caught:
        backup.run_backup()

    message = str(caught.value)
    assert "mongodump" in message
    assert "not installed" in message
    assert "Traceback" not in message
    assert archive_names(directory) == []
    assert not (directory / backup.LOCK_NAME).exists()


def test_second_backup_while_one_is_running_is_busy(backup_env, monkeypatch):
    monkeypatch.setenv("FAKE_MONGODUMP_SLEEP", "1")
    outcomes: list[object] = []

    def first() -> None:
        outcomes.append(backup.run_backup())

    thread = threading.Thread(target=first)
    thread.start()
    lock = backup_env.directory / backup.LOCK_NAME
    try:
        deadline = time.monotonic() + 5
        while not lock.exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        assert lock.exists()

        with pytest.raises(backup.BackupBusy):
            backup.run_backup()
    finally:
        thread.join(timeout=10)

    assert not thread.is_alive()
    assert len(outcomes) == 1
    assert len(archive_names(backup_env.directory)) == 1


def test_a_held_lock_makes_run_backup_busy_without_starting_anything(backup_env):
    lock = backup.BackupLock(backup_env.directory)
    with lock:
        with pytest.raises(backup.BackupBusy):
            backup.run_backup()
    assert archive_names(backup_env.directory) == []


def test_record_backup_run_uses_the_report_kind_and_counts(monkeypatch):
    calls: list[tuple] = []
    monkeypatch.setattr(
        "sgc.repo.runs.start_run",
        lambda kind, params: calls.append(("start", kind, params)) or "run-1",
    )
    monkeypatch.setattr(
        "sgc.repo.runs.finish_run",
        lambda run_id, status, counts=None, error=None: calls.append(
            ("finish", run_id, status, counts)
        )
        or True,
    )
    result = backup.BackupResult(path=Path("/tmp/sgc-x.gz"), size=1234, seconds=2.5)

    assert backup.record_backup_run(result) == "run-1"
    assert [call[0] for call in calls] == ["start", "finish"]
    assert calls[0][1] == "report"
    assert calls[0][2]["source"] == "settings/data"
    assert calls[0][2]["archive"] == "sgc-x.gz"
    assert calls[1][2] == "ok"
    assert calls[1][3] == {"bytes": 1234, "seconds": 2.5}


# ---------------------------------------------------------------------------
# The screen and its POST
# ---------------------------------------------------------------------------


def test_screen_shows_configured_path_real_size_and_the_eleven_collections(
    client, backup_env
):
    write_archive(
        backup_env.directory, "sgc-2026-12-08-1042.gz", size=2048, mtime=1000
    )
    body = client.get("/settings/data").text

    assert str(backup_env.directory) in body
    assert "sgc-2026-12-08-1042.gz" in body
    assert "2.0 KB" in body  # on disk total, from the real file size
    assert "11 collections · 34 indexes" in body
    assert body.count('<td class="mono">') >= 11
    assert "No backups yet" not in body
    assert '<a class="nav-item active" href="/settings/data">' in body
    assert "restore" not in body.lower()


def test_screen_has_an_honest_empty_state(client, backup_env):
    body = client.get("/settings/data").text
    assert "No backups yet" in body
    assert "never" in body
    assert "0 B" in body
    assert "MongoDB is not reachable" in body
    assert 'class="empty"' in body


def test_post_creates_one_archive_and_redirects_with_the_result(
    client, backup_env, monkeypatch
):
    monkeypatch.setattr(backup, "record_backup_run", lambda result: "run-1")

    response = client.post("/settings/data/backup", follow_redirects=False)

    assert response.status_code == 303
    location = response.headers["location"]
    assert location.startswith("/settings/data?")
    assert "backed_up=sgc-" in location
    assert "seconds=" in location
    assert len(archive_names(backup_env.directory)) == 1

    page = client.get(location)
    assert page.status_code == 200
    assert "Backed up." in page.text
    assert "sgc-" in page.text


def test_post_prunes_to_three_when_three_already_exist(
    client, backup_env, monkeypatch
):
    monkeypatch.setattr(backup, "record_backup_run", lambda result: "run-1")
    for index, name in enumerate(
        (
            "sgc-2026-12-01-1000.gz",
            "sgc-2026-12-02-1000.gz",
            "sgc-2026-12-03-1000.gz",
        )
    ):
        write_archive(backup_env.directory, name, mtime=100 + index)

    response = client.post("/settings/data/backup", follow_redirects=False)

    assert response.status_code == 303
    names = archive_names(backup_env.directory)
    assert len(names) == 3
    assert "sgc-2026-12-01-1000.gz" not in names
    assert len([name for name in names if name not in {
        "sgc-2026-12-02-1000.gz",
        "sgc-2026-12-03-1000.gz",
    }]) == 1


def test_post_while_locked_returns_409_and_starts_nothing(client, backup_env):
    lock = backup.BackupLock(backup_env.directory)
    with lock:
        response = client.post("/settings/data/backup", follow_redirects=False)

    assert response.status_code == 409
    assert "already running" in response.text
    assert archive_names(backup_env.directory) == []


def test_post_without_mongodump_shows_a_readable_message_not_a_traceback(
    client, tmp_path, monkeypatch
):
    empty = tmp_path / "no-tools"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))

    response = client.post("/settings/data/backup", follow_redirects=False)

    assert response.status_code == 500
    assert "mongodump is not installed" in response.text
    assert "Backup failed" in response.text
    assert "Traceback" not in response.text
    assert archive_names(backup.backup_dir()) == []


def test_screen_lists_only_the_five_tools_and_no_write_verb(client):
    body = client.get("/settings/data").text
    tool_cells = re.findall(r'<td class="mono">([a-z_]+)</td>', body)
    for name in ("list_collections", "describe", "find", "aggregate", "count"):
        assert name in body
    for word in ("insert", "update", "delete", "drop", "write", "replace"):
        assert word not in tool_cells


# ---------------------------------------------------------------------------
# The CLI helper that creates the read-only user
# ---------------------------------------------------------------------------


def test_ro_user_prints_exact_mongosh_commands_and_runs_nothing(capsys):
    assert cli.main(["ro-user"]) == 0
    output = capsys.readouterr().out

    assert "use sgc" in output
    assert 'user: "sgc_ro"' in output
    assert 'roles: [{ role: "read", db: "sgc" }]' in output
    assert "db.createUser" in output
    assert "prompt(" in output
    assert "mongodb+srv" not in output
