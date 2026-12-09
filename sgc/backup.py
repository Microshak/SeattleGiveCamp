"""Manual, gzipped MongoDB backups and their three-file retention rule.

The console copies the local ``sgc`` database on demand — no timer, no cron —
into ``SGC_BACKUP_DIR`` (default ``/media/microshak/Data3/sgc-backups``), which
is a different physical disk.  Every backup is one ``mongodump`` archive named
``sgc-<YYYY-MM-DD-HHMM>.gz``; a same-minute rerun gets a ``-2`` suffix instead of
overwriting the earlier archive.  After a successful dump the directory is
pruned to the newest ``keep`` files, with one guard: the file just written is
never deleted, even if a clock skew makes its mtime the oldest.

Only the process that wins :class:`BackupLock` runs the dump.  A second caller
raises :class:`BackupBusy`, which the screen turns into HTTP 409.  Nothing here
talks to MongoDB directly — ``mongodump`` does the reading — so importing this
module never opens a connection and the tests run with the database stopped.

The audit row is written by :func:`record_backup_run`, from the route, not from
:func:`run_backup`: a database that is down must not stop a backup from making
files, and the retention state lives on disk, not in Mongo.
"""

from __future__ import annotations

import json
import os
import queue
import subprocess
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Optional

#: Where the copies go unless ``SGC_BACKUP_DIR`` says otherwise.
DEFAULT_BACKUP_DIR = Path("/media/microshak/Data3/sgc-backups")

#: The retention rule, stated once: keep the newest three archives.
KEEP = 3

#: The local database the dump covers.  The policy is deliberately fixed.
DATABASE_NAME = "sgc"

#: ``mongodump`` exits when it is finished; this bounds a wedged process.
MONGODUMP_TIMEOUT = 600.0

#: A lock older than this is from a process that died, not a running backup.
STALE_LOCK_SECONDS = 6 * 60 * 60

LOCK_NAME = ".sgc-backup.lock"


class BackupError(RuntimeError):
    """A backup could not be made; the message is safe to show to the user."""


class BackupBusy(BackupError):
    """Another backup already holds the lock."""


@dataclass(frozen=True)
class BackupResult:
    """What one successful backup produced."""

    path: Path
    size: int
    seconds: float


@dataclass(frozen=True)
class BackupFile:
    """One archive already on disk, as the screen lists it."""

    path: Path
    name: str
    size: int
    mtime: float

    @property
    def when(self) -> datetime:
        """The archive's local timestamp (the moment the dump finished)."""
        return datetime.fromtimestamp(self.mtime)


def backup_dir() -> Path:
    """Return the configured backup directory, expanding ``~``."""
    raw = os.environ.get("SGC_BACKUP_DIR", "").strip()
    return Path(raw).expanduser() if raw else DEFAULT_BACKUP_DIR


def human_size(size: int) -> str:
    """Format a byte count the way the design's stat cards do."""
    value = float(size)
    if value < 1024:
        return f"{int(value)} B"
    for unit in ("KB", "MB", "GB", "TB"):
        value /= 1024
        if value < 1024:
            return f"{value:.1f} {unit}"
    return f"{value:.1f} PB"


def _archives(directory: Path) -> list[BackupFile]:
    """Return ``sgc-*.gz`` files in the directory, newest mtime first."""
    if not directory.is_dir():
        return []
    found: list[BackupFile] = []
    for path in directory.glob("sgc-*.gz"):
        try:
            if not path.is_file():
                continue
            stat = path.stat()
        except OSError:
            continue
        found.append(
            BackupFile(path=path, name=path.name, size=stat.st_size, mtime=stat.st_mtime)
        )
    found.sort(key=lambda item: (item.mtime, item.name), reverse=True)
    return found


def list_backups(directory: Optional[Path] = None) -> list[BackupFile]:
    """Public listing for the screen; newest first."""
    return _archives(Path(directory) if directory is not None else backup_dir())


def total_size(directory: Optional[Path] = None) -> int:
    """Bytes used by every archive the screen would list."""
    return sum(item.size for item in list_backups(directory))


def _stamp(moment: Optional[datetime] = None) -> str:
    return (moment or datetime.now()).strftime("%Y-%m-%d-%H%M")


def _archive_path(directory: Path, moment: Optional[datetime]) -> Path:
    """Pick a name, adding ``-2``, ``-3`` … if this minute is already taken."""
    base = f"sgc-{_stamp(moment)}"
    candidate = directory / f"{base}.gz"
    counter = 2
    while candidate.exists():
        candidate = directory / f"{base}-{counter}.gz"
        counter += 1
    return candidate


class BackupLock:
    """A one-file lock held for the duration of one dump.

    ``os.O_EXCL`` makes the create atomic across processes.  The file records
    the pid and start time; a file older than :data:`STALE_LOCK_SECONDS` is
    removed once and the create is retried, so a crashed process cannot block
    every future backup for ever.
    """

    def __init__(self, directory: Optional[Path] = None) -> None:
        self.directory = Path(directory) if directory is not None else backup_dir()
        self.path = self.directory / LOCK_NAME

    def _stale(self) -> bool:
        try:
            return time.time() - self.path.stat().st_mtime > STALE_LOCK_SECONDS
        except OSError:
            return False

    def __enter__(self) -> "BackupLock":
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise BackupError(
                f"cannot create the backup directory {self.directory}: {exc}"
            ) from None
        try:
            descriptor = os.open(
                self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600
            )
        except FileExistsError:
            if not self._stale():
                raise BackupBusy(
                    "a backup is already running; wait for it to finish "
                    f"(lock: {self.path})"
                ) from None
            try:
                self.path.unlink()
            except OSError:
                pass
            return self.__enter__()
        except OSError as exc:
            raise BackupError(f"cannot create the backup lock {self.path}: {exc}") from None
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(
                {
                    "pid": os.getpid(),
                    "started": datetime.now().isoformat(timespec="seconds"),
                },
                handle,
            )
        return self

    def __exit__(self, *exc_info: object) -> None:
        try:
            self.path.unlink()
        except FileNotFoundError:
            pass
        except OSError:
            pass


def _prune(directory: Path, keep: int, newest: Path) -> list[Path]:
    """Delete archives beyond the newest *keep*, protecting *newest*."""
    removed: list[Path] = []
    archives = _archives(directory)
    for item in archives[keep:]:
        if item.path == newest:
            # Clock skew made the file just written look like the oldest.
            continue
        try:
            item.path.unlink()
        except FileNotFoundError:
            continue
        except OSError:
            continue
        removed.append(item.path)
    return removed


def _remove_partial(path: Path) -> None:
    try:
        path.unlink()
    except OSError:
        pass


def run_backup(
    *,
    keep: int = KEEP,
    now: Optional[datetime] = None,
    directory: Optional[Path] = None,
) -> BackupResult:
    """Run one gzipped ``mongodump``, prune to *keep*, and return the archive.

    Raises :class:`BackupBusy` when another run holds the lock and
    :class:`BackupError` for every other failure, including a missing
    ``mongodump`` binary.  The error messages name what the user can fix.
    """
    if keep < 1:
        raise ValueError("keep must be at least 1")
    target_dir = Path(directory) if directory is not None else backup_dir()
    with BackupLock(target_dir):
        try:
            target_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise BackupError(
                f"cannot create the backup directory {target_dir}: {exc}"
            ) from None

        target = _archive_path(target_dir, now)
        command = [
            "mongodump",
            "--gzip",
            "--db",
            DATABASE_NAME,
            f"--archive={target}",
        ]
        started = time.perf_counter()
        try:
            completed = subprocess.run(
                command,
                capture_output=True,
                text=True,
                timeout=MONGODUMP_TIMEOUT,
                check=False,
            )
        except FileNotFoundError:
            raise BackupError(
                "mongodump is not installed (or not on PATH). Install the "
                "MongoDB database tools, then press “Back up now” again."
            ) from None
        except subprocess.TimeoutExpired:
            _remove_partial(target)
            raise BackupError(
                f"mongodump did not finish within {MONGODUMP_TIMEOUT:.0f} s; "
                "nothing was kept."
            ) from None
        except OSError as exc:
            _remove_partial(target)
            raise BackupError(f"could not run mongodump: {exc}") from None
        elapsed = time.perf_counter() - started

        if completed.returncode != 0:
            detail = (completed.stderr or completed.stdout or "").strip()
            _remove_partial(target)
            message = f"mongodump exited with status {completed.returncode}"
            raise BackupError(f"{message}: {detail}" if detail else message)
        try:
            size = target.stat().st_size
        except OSError:
            _remove_partial(target)
            raise BackupError(
                "mongodump reported success but wrote no archive; nothing was kept."
            ) from None
        if size == 0:
            _remove_partial(target)
            raise BackupError(
                "mongodump wrote an empty archive; nothing was kept."
            )

        _prune(target_dir, keep, target)
        return BackupResult(path=target, size=size, seconds=elapsed)


def record_backup_run(result: BackupResult, *, timeout: float = 0.75) -> Optional[str]:
    """Write one ``runs`` row for the backup, bounded so a dead DB cannot hang.

    ``sgc/enums.py`` stays frozen: there is no ``backup`` run kind, so the row
    uses the existing ``report`` kind and tags itself with
    ``params.source = settings/data``.  Returns the run id, or ``None`` when
    the database is unreachable or slow — the archive is already safe on disk.
    """
    box: queue.Queue = queue.Queue(maxsize=1)

    def write() -> None:
        try:
            from sgc.repo.runs import finish_run, start_run

            run_id = start_run(
                "report",
                {
                    "source": "settings/data",
                    "archive": result.path.name,
                },
            )
            finish_run(
                run_id,
                "ok",
                counts={
                    "bytes": result.size,
                    "seconds": round(result.seconds, 3),
                },
            )
            box.put(str(run_id))
        except Exception:
            box.put(None)

    thread = threading.Thread(target=write, daemon=True, name="sgc-backup-run")
    thread.start()
    try:
        return box.get(timeout=timeout)
    except queue.Empty:
        return None
