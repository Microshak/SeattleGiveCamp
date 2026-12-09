"""The templates themselves: files in ``GMailer/email`` (PRD 45).

A template is an HTML file, not a Mongo document.  Keeping it a file means the
existing sender still reads it, ``git diff`` shows exactly what changed, and a
mistake can be reverted with the backup this module keeps.

Every save copies the previous file to ``GMailer/email/.bak/{name}-{timestamp}.html``
*before* replacing the template atomically (temp file in the same directory,
then ``os.replace``), so a crash cannot leave a half-written template behind.
Names are path-safe by construction: one optional ``.html`` suffix, no ``..``,
no separators, and the resolved path must still be directly inside the template
directory.
"""

from __future__ import annotations

import os
import re
import shutil
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from sgc.config import REPO_ROOT

TEMPLATES_SUBDIR = ("GMailer", "email")
BACKUP_DIRNAME = ".bak"
SUFFIX = ".html"

#: One optional ``.html`` suffix, a leading letter or digit, then letters,
#: digits, dots, underscores and dashes.  A name with a space is rejected rather
#: than silently accepted: the sender's ``EMAIL_HTML_FILE`` names are plain.
_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")

_LOCK = threading.Lock()


class TemplateError(ValueError):
    """A template file operation refused to run.

    ``code`` is stable and maps once to the HTTP status the route returns.
    """

    HTTP_STATUS = {
        "invalid_name": 400,
        "not_found": 404,
        "exists": 409,
    }

    def __init__(self, code: str, message: str = "") -> None:
        self.code = code
        self.http_status = self.HTTP_STATUS.get(code, 422)
        super().__init__(message or code)


def templates_dir() -> Path:
    """The directory the console edits; ``SGC_TEMPLATES_DIR`` is a test override."""
    override = os.environ.get("SGC_TEMPLATES_DIR", "").strip()
    if override:
        return Path(override).expanduser().resolve()
    return REPO_ROOT.joinpath(*TEMPLATES_SUBDIR).resolve()


def normalize_name(name: str) -> str:
    """Return the plain file stem for *name*, or raise ``invalid_name``.

    ``university.html`` and ``university`` both name ``university.html``.  The
    resolved path is checked as well as the characters, so ``..`` can never
    escape the template directory even if the regex is changed later.
    """
    raw = str(name or "").strip()
    if raw.lower().endswith(SUFFIX):
        raw = raw[: -len(SUFFIX)]
    if not raw:
        raise TemplateError("invalid_name", "A template name is required.")
    if ".." in raw or raw.startswith(".") or not _NAME_RE.match(raw):
        raise TemplateError(
            "invalid_name",
            f"{name!r} is not a template name. Use letters, digits, dots, dashes "
            "or underscores; no folders.",
        )
    directory = templates_dir()
    target = (directory / f"{raw}{SUFFIX}").resolve()
    if target.parent != directory:
        raise TemplateError("invalid_name", f"{name!r} escapes the template folder.")
    return raw


def path_for(name: str) -> Path:
    """The absolute path of the template *name* names."""
    return templates_dir() / f"{normalize_name(name)}{SUFFIX}"


def exists(name: str) -> bool:
    try:
        return path_for(name).is_file()
    except TemplateError:
        return False


def list_templates() -> list[dict[str, Any]]:
    """Every editable template, sorted by id.  Reads the filesystem only."""
    directory = templates_dir()
    if not directory.is_dir():
        return []
    rows: list[dict[str, Any]] = []
    for path in sorted(directory.glob(f"*{SUFFIX}")):
        if not path.is_file():
            continue
        try:
            stem = normalize_name(path.stem)
        except TemplateError:
            continue
        try:
            stat = path.stat()
        except OSError:
            continue
        rows.append(
            {
                "id": stem,
                "name": stem,
                "file": path.name,
                "bytes": stat.st_size,
                "saved_at": datetime.fromtimestamp(stat.st_mtime, timezone.utc),
            }
        )
    return rows


def read(name: str) -> str:
    """The template body.  A missing file is ``not_found``, never an empty string."""
    path = path_for(name)
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise TemplateError(
            "not_found", f"No template file is named {path.name}."
        ) from None
    except OSError as exc:
        raise TemplateError("unreadable", f"Cannot read {path.name}: {exc}") from None


def read_plain_text(name: str) -> Optional[str]:
    """The sibling ``.txt`` body when one exists, else ``None``.

    The sender does not read this file; it is the plain-text alternative the
    checks look for and the editor can keep beside the HTML.
    """
    try:
        path = path_for(name).with_suffix(".txt")
    except TemplateError:
        return None
    try:
        return path.read_text(encoding="utf-8")
    except (FileNotFoundError, OSError):
        return None


def _backup_name(stem: str) -> Path:
    return templates_dir() / BACKUP_DIRNAME / (
        f"{stem}-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S-%f')}{SUFFIX}"
    )


def _fsync_directory(directory: Path) -> None:
    try:
        descriptor = os.open(directory, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(descriptor)
    except OSError:
        pass
    finally:
        os.close(descriptor)


def _atomic_write_text(target: Path, text: str) -> None:
    """Write *text* beside *target*, then replace it in one step."""
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{target.name}.",
        suffix=".tmp",
        dir=str(target.parent),
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, target)
    except BaseException:
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass
        raise
    _fsync_directory(target.parent)


def write(name: str, html: str) -> dict[str, Any]:
    """Save *html* as *name*, backing up the previous file first.

    Returns ``{id, file, bytes, backup, saved_at}``.  The backup is made before
    the replace, so "saving twice leaves two copies" holds even when the two
    saves are milliseconds apart (the timestamp carries microseconds).
    """
    stem = normalize_name(name)
    path = templates_dir() / f"{stem}{SUFFIX}"
    if not path.is_file():
        raise TemplateError("not_found", f"No template file is named {path.name}.")
    text = str(html)
    with _LOCK:
        backup: Optional[Path] = None
        if path.is_file():
            backups = templates_dir() / BACKUP_DIRNAME
            backups.mkdir(parents=True, exist_ok=True)
            backup = _backup_name(stem)
            while backup.exists():  # pragma: no cover - microsecond collision
                backup = backup.with_name(f"{backup.stem}-1{SUFFIX}")
            shutil.copy2(path, backup)
        _atomic_write_text(path, text)
    return {
        "id": stem,
        "file": path.name,
        "bytes": len(text.encode("utf-8")),
        "backup": str(backup) if backup is not None else "",
        "saved_at": datetime.now(timezone.utc),
    }


def duplicate(name: str) -> str:
    """Copy *name* to ``{name}-copy.html`` (or ``-copy-2`` …); return the new id."""
    source = path_for(name)
    if not source.is_file():
        raise TemplateError("not_found", f"No template file is named {source.name}.")
    stem = source.stem
    with _LOCK:
        candidate = f"{stem}-copy"
        if (templates_dir() / f"{candidate}{SUFFIX}").exists():
            for number in range(2, 1000):
                candidate = f"{stem}-copy-{number}"
                if not (templates_dir() / f"{candidate}{SUFFIX}").exists():
                    break
            else:  # pragma: no cover - defensive
                raise TemplateError("exists", "Too many copies of this template.")
        target = templates_dir() / f"{candidate}{SUFFIX}"
        shutil.copy2(source, target)
    return candidate


__all__ = [
    "BACKUP_DIRNAME",
    "TemplateError",
    "duplicate",
    "exists",
    "list_templates",
    "normalize_name",
    "path_for",
    "read",
    "read_plain_text",
    "templates_dir",
    "write",
]
