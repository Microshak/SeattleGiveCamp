"""The event's facts: one YAML file, one loader, one set of renderers.

``facts.yaml`` at the repository root is the only place the event year, dates,
venue, EIN and donate URL are written.  Templates ask for a *rendered line*
instead of typing the fact themselves, so a fact that is not known yet can only
produce its honest placeholder, never a stale value.

Placeholders, by renderer:

``venue_line``
    ``venue announced soon`` while ``event.venue`` is ``null``.
``event_dates``
    ``dates announced soon`` while ``event.dates.start`` is ``null``.
``event_year``
    ``year announced soon`` while ``event.year`` is not set.
``donate_url``
    The empty string while ``links.donate`` is empty (callers omit the link).
``unsubscribe_line``
    A plain-text footer line; it never returns ``None``.
``ein``
    ``EIN not set`` while ``org.ein`` is empty.

The file is a file, not a Mongo document: it stays greppable and diffable.  It
is cached per process and keyed on the file's stat data, and :func:`write_facts`
replaces it atomically (temp file + ``os.replace``) so a crash cannot leave a
truncated YAML file behind.
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
from datetime import date
from pathlib import Path
from typing import Any, Mapping, Optional, Union

import yaml
from pydantic import BaseModel, ConfigDict, ValidationError

from sgc.config import REPO_ROOT

FACTS_PATH = REPO_ROOT / "facts.yaml"
DIST_PATH = REPO_ROOT / "dist" / "facts.json"

VENUE_PLACEHOLDER = "venue announced soon"
DATES_PLACEHOLDER = "dates announced soon"
YEAR_PLACEHOLDER = "year announced soon"

FactsSource = Union["Facts", Mapping[str, Any]]


class FactsError(RuntimeError):
    """A facts file that cannot be read, parsed or validated.

    The message always names the file and the key (``event.dates.start``), so
    the console can show it without a traceback.
    """


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Dates(_Model):
    start: Optional[date]
    end: Optional[date]


class Venue(_Model):
    name: str
    address: str
    city: str
    state: str
    zip: str


class Address(_Model):
    line1: str
    city: str
    state: str
    zip: str


class Event(_Model):
    name: str
    year: int
    dates: Dates
    venue: Optional[Venue]
    format: str
    # PRD 49: the volunteer signup target.  Optional because the number is
    # disputed at the source; ``None`` renders "target not set", never a guess.
    volunteer_target: Optional[int] = None


class Org(_Model):
    legal_name: str
    ein: str
    status: str
    address: Address
    founded: int


class Links(_Model):
    site: str
    donate: str
    apply: str
    volunteer_signup: str


class Contact(_Model):
    email: str
    phone: Optional[str]


class Tier(_Model):
    name: str
    amount: int


class Facts(_Model):
    event: Event
    org: Org
    links: Links
    contact: Contact
    tiers: list[Tier]


CacheKey = tuple[int, int, int]
_CACHE: dict[Path, tuple[CacheKey, Facts]] = {}
_LOCK = threading.Lock()


def facts_path() -> Path:
    """Return the facts file for this process.

    ``SGC_FACTS_PATH`` is a test/tooling override; normal runs use the file at
    the repository root.  It is a path, never a secret.
    """
    override = os.environ.get("SGC_FACTS_PATH", "").strip()
    if override:
        return Path(override).expanduser().resolve()
    return Path(FACTS_PATH).expanduser().resolve()


def _resolve_path(path: Optional[Union[Path, str]]) -> Path:
    if path is None:
        return facts_path()
    return Path(path).expanduser().resolve()


def _read_yaml(target: Path) -> Mapping[str, Any]:
    try:
        text = target.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise FactsError(f"facts file not found: {target}") from None
    except OSError as exc:
        raise FactsError(f"cannot read {target}: {exc}") from None
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        where = f" at line {mark.line + 1}, column {mark.column + 1}" if mark else ""
        problem = getattr(exc, "problem", None) or str(exc)
        raise FactsError(f"{target.name}: invalid YAML{where}: {problem}") from None
    if not isinstance(data, Mapping):
        raise FactsError(
            f"{target.name}: the top level must be a mapping with "
            "event, org, links, contact and tiers"
        )
    return data


def _describe_validation_error(exc: ValidationError, name: str) -> str:
    messages: list[str] = []
    for error in exc.errors():
        location = ".".join(str(part) for part in error["loc"])
        message = error["msg"]
        messages.append(f"{location}: {message}" if location else message)
    return f"{name}: " + "; ".join(messages)


def validate_facts(data: Mapping[str, Any], name: str = "facts.yaml") -> Facts:
    """Validate a mapping and turn a pydantic error into a readable message."""
    try:
        return Facts.model_validate(dict(data))
    except ValidationError as exc:
        raise FactsError(_describe_validation_error(exc, name)) from None


def _stat_key(target: Path) -> CacheKey:
    try:
        stat = target.stat()
    except FileNotFoundError:
        raise FactsError(f"facts file not found: {target}") from None
    except OSError as exc:
        raise FactsError(f"cannot read {target}: {exc}") from None
    return (stat.st_mtime_ns, stat.st_size, stat.st_ino)


def load_facts(path: Optional[Union[Path, str]] = None) -> Facts:
    """Load and validate ``facts.yaml``, cached until the file changes."""
    target = _resolve_path(path)
    key = _stat_key(target)
    with _LOCK:
        cached = _CACHE.get(target)
        if cached is not None and cached[0] == key:
            return cached[1]
    facts = validate_facts(_read_yaml(target), target.name)
    with _LOCK:
        _CACHE[target] = (key, facts)
    return facts


def clear_cache(path: Optional[Union[Path, str]] = None) -> None:
    """Forget the cached facts, all of them or just one path."""
    with _LOCK:
        if path is None:
            _CACHE.clear()
        else:
            _CACHE.pop(_resolve_path(path), None)


def dump_facts_yaml(facts: Facts) -> str:
    """Return the canonical ``facts.yaml`` text for *facts*."""
    data = facts.model_dump(mode="python")
    return yaml.safe_dump(
        data,
        sort_keys=False,
        allow_unicode=True,
        default_flow_style=False,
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
    target.parent.mkdir(parents=True, exist_ok=True)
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


def _as_facts(facts: FactsSource, target: Path) -> Facts:
    if isinstance(facts, Facts):
        return facts
    return validate_facts(facts, target.name)


def write_facts(
    facts: FactsSource, path: Optional[Union[Path, str]] = None
) -> Path:
    """Validate, serialise and atomically replace ``facts.yaml``.

    A failure before ``os.replace`` leaves the previous file untouched; a
    failure after it means the new file is already complete.
    """
    target = _resolve_path(path)
    validated = _as_facts(facts, target)
    text = dump_facts_yaml(validated)
    # Re-read what will hit disk: a serialisation bug must not be saved.
    validate_facts(yaml.safe_load(text), target.name)
    _atomic_write_text(target, text)
    clear_cache(target)
    return target


def publish_facts(
    facts: Optional[FactsSource] = None,
    out: Optional[Union[Path, str]] = None,
) -> Path:
    """Write the JSON the WordPress theme reads to ``dist/facts.json``."""
    validated = load_facts() if facts is None else facts
    resolved = (
        Path(out).expanduser().resolve()
        if out is not None
        else Path(DIST_PATH).expanduser().resolve()
    )
    if isinstance(validated, Facts):
        payload = validated.model_dump(mode="json")
    else:
        payload = validate_facts(validated).model_dump(mode="json")
    _atomic_write_text(resolved, json.dumps(payload, indent=2) + "\n")
    return resolved


# ---------------------------------------------------------------------------
# Renderers — every one returns a string, never ``None``.
# ---------------------------------------------------------------------------


def venue_line() -> str:
    """Name and address on one line, or the honest placeholder."""
    venue = load_facts().event.venue
    if venue is None:
        return VENUE_PLACEHOLDER
    parts = [
        venue.name,
        venue.address,
        venue.city,
        f"{venue.state} {venue.zip}".strip(),
    ]
    line = ", ".join(part for part in parts if part)
    return line or VENUE_PLACEHOLDER


def _long_date(value: date) -> str:
    return f"{value.strftime('%B')} {value.day}, {value.year}"


def event_dates() -> str:
    """A human date range, or the honest placeholder."""
    dates = load_facts().event.dates
    if dates.start is None:
        return DATES_PLACEHOLDER
    if dates.end is None or dates.end == dates.start:
        return _long_date(dates.start)
    if dates.start.year == dates.end.year and dates.start.month == dates.end.month:
        return (
            f"{dates.start.strftime('%B')} {dates.start.day}"
            f"–{dates.end.day}, {dates.end.year}"
        )
    if dates.start.year == dates.end.year:
        return (
            f"{dates.start.strftime('%B')} {dates.start.day} – "
            f"{dates.end.strftime('%B')} {dates.end.day}, {dates.end.year}"
        )
    return f"{_long_date(dates.start)} – {_long_date(dates.end)}"


def event_year() -> str:
    """The event year as text, or the honest placeholder."""
    year = load_facts().event.year
    return str(year) if year else YEAR_PLACEHOLDER


def donate_url() -> str:
    """The donate link, or ``""`` so a template can omit the button."""
    return load_facts().links.donate


def unsubscribe_line() -> str:
    """The plain-text unsubscribe footer; the console has no public endpoint."""
    return "Unsubscribe: reply to this email."


def ein() -> str:
    """The EIN as text, or an honest placeholder."""
    value = load_facts().org.ein
    return value if value else "EIN not set"
