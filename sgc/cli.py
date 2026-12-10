"""Admin CLI: ``python -m sgc.cli <command>``.

Every command is non-interactive.  ``--json`` prints machine-readable output for
the migration gates; no command ever prints the MongoDB URI or a password.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Optional

from bson import ObjectId
from bson import json_util
from pymongo.errors import PyMongoError

from sgc import __version__
from sgc import backup as backup_lib
from sgc.config import REPO_ROOT, load_settings, redact
from sgc.db import get_client, get_db, ping, reset_client
from sgc.enums import HEARTBEAT_RUN_KIND
from sgc.repo import runs as runs_repo
from sgc.schema import COLLECTIONS, apply, check, counts, drop_all

NATURAL_KEYS = {
    "campaigns": "slug",
    "organizations": "dedupe_key",
    "people": "dedupe_key",
    "outreach": "event_key",
    "suppressions": "email_normalized",
    "channels": "channel_id",
    "forms": "url_normalized",
    "sponsorship_agreements": "_id",
    "runs": "_id",
    "settings": "_id",
}


def _dump(value: Any) -> str:
    return json_util.dumps(value, indent=2, default=str)


def _jsonable(value: Any) -> Any:
    return json.loads(json_util.dumps(value, default=str))


def _cast(value: str) -> Any:
    try:
        return json.loads(value)
    except (ValueError, TypeError):
        return value


def _print(value: Any, as_json: bool = False) -> None:
    if as_json:
        print(_dump(value))
    elif isinstance(value, (dict, list)):
        print(json.dumps(_jsonable(value), indent=2, default=str))
    else:
        print(value)


def cmd_ping(args: argparse.Namespace) -> int:
    result = ping()
    settings = load_settings()
    if args.verbose:
        print(f"sgc {__version__}")
        print(f"uri (redacted): {redact(settings.mongodb_uri)}")
        print(f"uri source: {settings.source_key}")
        print(f"env file: {settings.env_file}")
        print(f"backend: {settings.backend}")
    if not result["ok"]:
        print(f"ping failed: {result['error']}", file=sys.stderr)
        return 3
    print(f"server version: {result['version']}")
    print(f"db: {result['db']}")
    print(f"collections: {result['collections']}")
    print(f"backend: {result['backend']}")
    if result["collections"] == 0:
        return 0
    report = check(get_db())
    if not report.ok:
        for problem in report.problems:
            print(f"schema problem: {problem}", file=sys.stderr)
        return 1
    return 0


def cmd_stats(args: argparse.Namespace) -> int:
    db = get_db()
    values = counts(db)
    if args.json:
        print(_dump({"db": db.name, "collections": values}))
        return 0
    print(f"database: {db.name}")
    for name in COLLECTIONS:
        print(f"{name:16s} {values[name]:8d}")
    print(f"{'total':16s} {sum(values.values()):8d}")
    return 0


def cmd_schema_apply(args: argparse.Namespace) -> int:
    report = apply(get_db(), validators=not args.no_validators, strict=args.strict)
    for name in report.created:
        print(f"created: {name}")
    for name in report.updated:
        print(f"updated: {name}")
    for name in report.indexes:
        print(f"index: {name}")
    for problem in report.problems:
        print(f"problem: {problem}", file=sys.stderr)
    if report.ok:
        print("schema apply: ok")
        return 0
    print("schema apply: failed", file=sys.stderr)
    return 1


def cmd_schema_check(args: argparse.Namespace) -> int:
    report = check(get_db())
    if args.json:
        print(
            _dump(
                {
                    "ok": report.ok,
                    "collections": report.collections,
                    "problems": report.problems,
                }
            )
        )
    else:
        for name, info in report.collections.items():
            print(
                f"{name:16s} count={info['count']:<8d} "
                f"indexes={'ok' if info['indexes_ok'] else 'FAIL':4s} "
                f"validator={'ok' if info['validator_ok'] else 'FAIL':4s} "
                f"action={info['validation_action']}"
            )
        for problem in report.problems:
            print(f"problem: {problem}", file=sys.stderr)
    if report.ok:
        print("schema check: ok")
        return 0
    print("schema check: failed", file=sys.stderr)
    return 1


def cmd_schema_drop(args: argparse.Namespace) -> int:
    if not args.yes:
        print("refusing: schema drop requires --yes", file=sys.stderr)
        return 2
    db = get_db()
    try:
        dropped = drop_all(db)
    except (PermissionError, PyMongoError) as exc:
        print(f"refusing: {exc}", file=sys.stderr)
        return 2
    print(f"dropped {len(dropped)} collection(s) from {db.name}: {', '.join(dropped)}")
    return 0


def _collection(name: str):
    db = get_db()
    if name not in COLLECTIONS:
        raise SystemExit(f"unknown collection {name!r}; choose from {', '.join(COLLECTIONS)}")
    return db[name]


def cmd_get(args: argparse.Namespace) -> int:
    collection = _collection(args.collection)
    key = NATURAL_KEYS[args.collection]
    oid = ObjectId(args.identifier) if ObjectId.is_valid(args.identifier) else None
    doc = None
    if oid is not None:
        doc = collection.find_one({"_id": oid})
    if doc is None:
        doc = collection.find_one({key: args.identifier})
    if doc is None and key != "dedupe_key":
        doc = collection.find_one({"name": args.identifier})
    if doc is None:
        print("not found", file=sys.stderr)
        return 1
    if args.json:
        print(_dump(doc))
    else:
        print(
            json.dumps(
                {k: v for k, v in _jsonable(doc).items() if k != "legacy"},
                indent=2,
                default=str,
            )
        )
    return 0


def cmd_query(args: argparse.Namespace) -> int:
    collection = _collection(args.collection)
    query: dict[str, Any] = {}
    for expression in args.where or []:
        if "=" not in expression:
            raise SystemExit(f"--where expects field=value, got {expression!r}")
        field, _, raw = expression.partition("=")
        query[field.strip()] = _cast(raw.strip())
    cursor = collection.find(query).sort([("_id", 1)])
    if args.limit:
        cursor = cursor.limit(int(args.limit))
    docs = list(cursor)
    if args.json:
        print(_dump(docs))
    else:
        print(f"{len(docs)} document(s) in {args.collection}")
        for doc in docs:
            safe = {k: v for k, v in _jsonable(doc).items() if k not in ("legacy",)}
            print(json.dumps(safe, indent=2, default=str))
    return 0



# ---------------------------------------------------------------------------
# PRD 27: channel / campaign convenience commands
# ---------------------------------------------------------------------------

VOLUNTEER_CAMPAIGN = "volunteer-channels-2026"


def cmd_channel(args: argparse.Namespace) -> int:
    from sgc.repo import channels as channels_repo

    if args.channel_command == "list":
        rows = channels_repo.list_channels(args.campaign or VOLUNTEER_CAMPAIGN, status=args.status)
        if args.platform:
            rows = [row for row in rows if row.get("platform") == args.platform]
        if args.json:
            print(_dump(rows))
        else:
            print(f"{len(rows)} channel(s) in {args.campaign or VOLUNTEER_CAMPAIGN}")
            for row in rows:
                print(
                    f"{row.get('priority', 0):>2} {row.get('channel_id', ''):<28} "
                    f"{row.get('platform', ''):<14} {row.get('status', ''):<10} "
                    f"{row.get('name', '')}"
                )
        return 0

    if args.channel_command == "set-status":
        if not channels_repo.get_channel(args.channel_id):
            print(f"channel not found: {args.channel_id}", file=sys.stderr)
            return 1
        channels_repo.set_status(args.channel_id, args.status, note=args.note, by="cli")
        print(f"{args.channel_id}: status={args.status}")
        return 0

    if args.channel_command == "export-copy":
        rows = channels_repo.list_channels(args.campaign or VOLUNTEER_CAMPAIGN)
        if args.channel_id:
            rows = [row for row in rows if row.get("channel_id") == args.channel_id]
        if not rows:
            print("no matching channels", file=sys.stderr)
            return 1
        out = Path(args.out) if args.out else None
        written = 0
        for row in rows:
            copy = row.get("copy") or {}
            text = copy.get("text") or ""
            if not text.strip() and not (copy.get("body") or "").strip():
                continue
            if out and out.suffix == ".md" and len(rows) == 1:
                target = out
            else:
                directory = out or (REPO_ROOT / "volunteer_campaign" / "outreach")
                target = Path(directory) / f"{row['channel_id']}.md"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(
                f"# {row.get('name', row['channel_id'])}\n\n"
                f"Channel: `{row['channel_id']}` | Platform: `{row.get('platform', '')}`\n\n"
                f"Tracked link: {row.get('tracked_link', '')}\n\n---\n\n{text}\n",
                encoding="utf-8",
            )
            written += 1
        print(f"wrote {written} copy file(s)")
        return 0
    return 2


def cmd_campaign(args: argparse.Namespace) -> int:
    from sgc.repo import campaigns as campaigns_repo

    rows = campaigns_repo.list_campaigns(args.status)
    if args.json:
        print(_dump(rows))
    else:
        for row in rows:
            print(
                f"{row.get('slug', ''):<28} {row.get('kind', ''):<24} "
                f"{row.get('status', ''):<10} {row.get('name', '')}"
            )
    return 0



# ---------------------------------------------------------------------------
# PRD 28: forms / organization note commands
# ---------------------------------------------------------------------------


def cmd_forms(args: argparse.Namespace) -> int:
    from sgc.repo import forms as forms_repo

    if args.forms_command == "list":
        rows = forms_repo.list_forms(args.status)
        if args.json:
            print(_dump(rows))
        else:
            print(f"{len(rows)} form(s)")
            for row in rows:
                print(f"{row.get('status', ''):<12} {row.get('company', ''):<36} {row.get('url', '')}")
        return 0
    if args.forms_command == "add":
        inserted = forms_repo.add_form(args.company, args.url)
        if inserted is None:
            print("form already exists (normalized URL match)", file=sys.stderr)
            return 1
        print(f"added form {inserted}")
        return 0
    return 2


def cmd_org(args: argparse.Namespace) -> int:
    from sgc.repo import organizations as orgs_repo

    if args.org_command == "note":
        org = orgs_repo.get_org(args.identifier) if ObjectId.is_valid(args.identifier) else None
        if org is None:
            org = orgs_repo.find_org_by_domain(args.identifier)
        if org is None:
            print(f"organization not found: {args.identifier}", file=sys.stderr)
            return 1
        orgs_repo.add_note(org["_id"], args.text, "cli")
        print(f"note added to {org.get('name', args.identifier)}")
        return 0
    if args.org_command == "call":
        from datetime import datetime, timezone

        from sgc.repo import outreach

        org = orgs_repo.get_org(args.identifier) if ObjectId.is_valid(args.identifier) else None
        if org is None:
            org = orgs_repo.find_org_by_domain(args.identifier)
        if org is None:
            print(f"organization not found: {args.identifier}", file=sys.stderr)
            return 1
        now = datetime.now(timezone.utc)
        day = now.strftime("%Y-%m-%d")
        existing = get_db()["outreach"].count_documents(
            {"event_key": {"$regex": f"^call\\|{org['_id']}\\|{day}\\|"}}
        )
        event_key = f"call|{org['_id']}|{day}|{existing + 1}"
        phones = org.get("phones") or []
        outreach.log_event(
            {
                "event_key": event_key,
                "campaign_slug": "venue-2026",
                "channel": "phone_call",
                "status": "sent",
                "at": now,
                "actor": "mike",
                "org_id": org["_id"],
                "org_kind": "venue",
                "recipient": {
                    "name": org.get("name", ""),
                    "phone_e164": phones[0].get("e164", "") if phones else "",
                },
                "meta": {
                    "outcome": args.outcome,
                    "note": args.note or "",
                    "duration_s": args.duration,
                },
            }
        )
        stage = {"voicemail": "contacted", "spoke": "contacted", "callback": "contacted",
                 "declined": "declined", "visit_scheduled": "visit_scheduled"}.get(args.outcome)
        if stage:
            orgs_repo.set_pipeline(org["_id"], stage=stage)
        print(f"call logged for {org.get('name', args.identifier)}: {args.outcome}")
        return 0
    return 2


# ---------------------------------------------------------------------------
# PRD 41: event facts
# ---------------------------------------------------------------------------


def cmd_facts(args: argparse.Namespace) -> int:
    from sgc.facts import (
        FactsError,
        dump_facts_yaml,
        load_facts,
        publish_facts,
    )

    if args.facts_command == "show":
        try:
            facts = load_facts()
        except FactsError as exc:
            print(f"facts: {exc}", file=sys.stderr)
            return 1
        print(dump_facts_yaml(facts), end="")
        return 0
    if args.facts_command == "publish":
        try:
            target = publish_facts()
        except (FactsError, OSError) as exc:
            print(f"facts: {exc}", file=sys.stderr)
            return 1
        print(f"wrote {target}")
        return 0
    return 2


# ---------------------------------------------------------------------------
# PRD 50: the grant calendar's two known reporting obligations
# ---------------------------------------------------------------------------


def cmd_grants(args: argparse.Namespace) -> int:
    """``grants seed`` writes TEEEM's two reports and nothing else."""
    from sgc.grants import seed as seed_lib

    if args.grants_command == "seed":
        result = seed_lib.seed_reports()
        for line in seed_lib.describe(result):
            print(line)
        return 0
    return 2


# ---------------------------------------------------------------------------
# PRD 53: the read-only Mongo user the MCP server connects as
# ---------------------------------------------------------------------------


RO_USER_COMMANDS = """\
// Run these two commands in mongosh, once, as a user that can create users.
// Nothing here is executed by this CLI.
use sgc
db.createUser({
  user: "sgc_ro",
  pwd: prompt("sgc_ro password: "),
  roles: [{ role: "read", db: "sgc" }]
})

// Then give the MCP client this connection string (replace the password):
// SGC_RO_URI="mongodb://sgc_ro:<password>@127.0.0.1:27017/sgc?authSource=sgc"
"""


def cmd_ro_user(args: argparse.Namespace) -> int:
    """Print the exact ``mongosh`` commands that create ``sgc_ro``; run none."""
    print(RO_USER_COMMANDS, end="")
    return 0


# ---------------------------------------------------------------------------
# PRD 56: one command that says what is broken and what to do about it
# ---------------------------------------------------------------------------

DOCTOR_OK = "ok"
DOCTOR_WARN = "warn"
DOCTOR_FAIL = "fail"

#: Seconds the app probe and the Mongo server selection may take.
DOCTOR_TIMEOUT = 5.0

#: Free space the filesystem holding the repo must keep.
DOCTOR_MIN_FREE_BYTES = 1024**3  # 1 GiB

#: A heartbeat older than this is a stopped worker: two missed beats at the
#: worker's one-a-minute cadence (PRD 56 §7.6 — "stopped for 2 minutes reports
#: fail").  §3 words the same check as "a runs row in the last 5 minutes"; a
#: 5-minute window would still be green after two minutes of silence, so the
#: acceptance criterion's number is the one implemented.  See the PRD's
#: Execution notes.
WORKER_STALE_SECONDS = 120.0


@dataclass(frozen=True)
class DoctorLine:
    """One check: its name, the status word, and a reason a person can act on."""

    name: str
    status: str
    detail: str


def _doctor_age(seconds: float) -> str:
    """``42s`` / ``2m 05s`` / ``1h 03m`` — short enough for one table line."""
    total = int(max(0.0, seconds))
    if total < 60:
        return f"{total}s"
    minutes, rest = divmod(total, 60)
    if minutes < 60:
        return f"{minutes}m {rest:02d}s"
    hours, minutes = divmod(minutes, 60)
    return f"{hours}h {minutes:02d}m"


def _doctor_mongo() -> DoctorLine:
    """Mongo answers?  The one line whose fix is a ``sudo`` command."""
    try:
        # A stopped mongod must not hang the whole doctor for the driver's
        # default ten seconds; the cached client is created with this bound.
        get_client(serverSelectionTimeoutMS=int(DOCTOR_TIMEOUT * 1000))
    except Exception:
        pass  # ping() reports a configuration problem itself
    result = ping()
    if result.get("ok"):
        version = str(result.get("version") or "unknown")
        return DoctorLine(
            "mongo", DOCTOR_OK, f"connected to {result.get('db')} (server {version})"
        )
    error = " ".join(str(result.get("error") or "no answer").split())
    if len(error) > 140:
        error = error[:137].rstrip() + "..."
    return DoctorLine(
        "mongo", DOCTOR_FAIL, f"{error} — start it with: sudo systemctl start mongod"
    )


def _doctor_schema(mongo_ok: bool) -> DoctorLine:
    """Do the collections, indexes and validators match ``sgc/schema.py``?"""
    if not mongo_ok:
        return DoctorLine("schema", DOCTOR_WARN, "not checked: MongoDB is down")
    try:
        report = check(get_db())
    except Exception as exc:
        return DoctorLine("schema", DOCTOR_WARN, f"not checked: {exc}")
    if report.ok:
        return DoctorLine(
            "schema",
            DOCTOR_OK,
            f"{len(report.collections)} collections match sgc/schema.py",
        )
    shown = "; ".join(report.problems[:3])
    extra = f" (+{len(report.problems) - 3} more)" if len(report.problems) > 3 else ""
    return DoctorLine(
        "schema",
        DOCTOR_FAIL,
        f"{shown}{extra} — run: python -m sgc.cli schema apply",
    )


#: The file systemd loads for the units; ``doctor`` reads its port from here so a
#: service on a custom port is not reported as a dead app.  Overridable in tests.
DEPLOY_ENV_PATH = Path(__file__).resolve().parent.parent / "deploy" / "service.conf"


def _deploy_env(name: str) -> str:
    """A value from ``deploy/service.conf``, the file systemd loads for the units.

    The console listens on a port the TLS edge does not: the edge owns 8100 and
    forwards to the loopback port in this file.  Reading it here means ``doctor``
    probes the same port the service does instead of reporting the TLS listener
    as a dead app.  Real environment variables always win.
    """
    try:
        lines = DEPLOY_ENV_PATH.read_text(encoding="utf-8").splitlines()
    except OSError:
        return ""
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        if key.strip() == name:
            return value.strip()
    return ""


def _doctor_web_url() -> str:
    """The console's own root URL: the same ``SGC_HOST``/``SGC_PORT`` it reads."""
    host = os.environ.get("SGC_HOST", "").strip() or "127.0.0.1"
    port = (
        os.environ.get("SGC_PORT", "").strip()
        or _deploy_env("SGC_PORT")
        or "8100"
    )
    return f"http://{host}:{port}/"


def _doctor_app(url: Optional[str] = None) -> DoctorLine:
    """Is the web app answering?  ``fail`` = absent, ``warn`` = up but degraded."""
    target = url or _doctor_web_url()
    try:
        import httpx
    except ImportError as exc:  # pragma: no cover - httpx is a stack dependency
        return DoctorLine("app", DOCTOR_WARN, f"not checked: httpx is missing ({exc})")
    started = time.monotonic()
    try:
        response = httpx.get(target, follow_redirects=True, timeout=DOCTOR_TIMEOUT)
    except httpx.ConnectError:
        return DoctorLine(
            "app",
            DOCTOR_FAIL,
            f"nothing is listening on {target} — start it with: systemctl --user start sgc-web",
        )
    except httpx.ConnectTimeout:
        return DoctorLine(
            "app",
            DOCTOR_FAIL,
            f"timed out connecting to {target} — start it with: systemctl --user start sgc-web",
        )
    except httpx.TimeoutException:
        return DoctorLine(
            "app",
            DOCTOR_WARN,
            f"{target} accepted the connection but did not answer in "
            f"{DOCTOR_TIMEOUT:g}s (usually MongoDB) — see: journalctl --user -u sgc-web -n 20",
        )
    except httpx.HTTPError as exc:
        return DoctorLine("app", DOCTOR_FAIL, f"probe failed: {exc}")
    except Exception as exc:  # a malformed SGC_PORT/SGC_HOST must not crash a doctor
        return DoctorLine("app", DOCTOR_FAIL, f"probe failed: {exc}")
    elapsed_ms = (time.monotonic() - started) * 1000
    code = response.status_code
    if code < 400:
        return DoctorLine("app", DOCTOR_OK, f"{target} answered {code} in {elapsed_ms:.0f} ms")
    if code >= 500:
        return DoctorLine(
            "app",
            DOCTOR_WARN,
            f"{target} answered {code}: the process is up but the page failed "
            f"(usually MongoDB) — see: journalctl --user -u sgc-web -n 20",
        )
    return DoctorLine("app", DOCTOR_WARN, f"{target} answered {code}")


def _doctor_worker(
    mongo_ok: bool,
    *,
    now: Optional[datetime] = None,
    fetch: Optional[Any] = None,
) -> DoctorLine:
    """Is the worker alive?  A heartbeat query, never a process check."""
    if not mongo_ok:
        return DoctorLine("worker", DOCTOR_WARN, "not checked: MongoDB is down")
    read = fetch or runs_repo.last_run
    try:
        newest = read(HEARTBEAT_RUN_KIND)
    except Exception as exc:
        return DoctorLine("worker", DOCTOR_WARN, f"not checked: {exc}")
    if not newest:
        return DoctorLine(
            "worker",
            DOCTOR_FAIL,
            "no worker.heartbeat row yet — start it with: systemctl --user start sgc-worker",
        )
    started = newest.get("started_at")
    if not isinstance(started, datetime):
        return DoctorLine(
            "worker", DOCTOR_FAIL, "the newest heartbeat has no usable started_at"
        )
    if started.tzinfo is None:
        started = started.replace(tzinfo=timezone.utc)
    seconds = ((now or datetime.now(timezone.utc)) - started).total_seconds()
    if seconds >= WORKER_STALE_SECONDS:
        return DoctorLine(
            "worker",
            DOCTOR_FAIL,
            f"last heartbeat {_doctor_age(seconds)} ago "
            f"(stale after {int(WORKER_STALE_SECONDS)}s) — "
            "check: systemctl --user status sgc-worker",
        )
    return DoctorLine("worker", DOCTOR_OK, f"last heartbeat {_doctor_age(seconds)} ago")


def _doctor_backup() -> DoctorLine:
    """The backup directory, and the three-archive retention rule on disk."""
    directory = backup_lib.backup_dir()
    try:
        archives = backup_lib.list_backups(directory)
    except OSError as exc:
        return DoctorLine("backup", DOCTOR_WARN, f"not checked: {exc}")
    if not directory.is_dir():
        return DoctorLine(
            "backup",
            DOCTOR_WARN,
            f"{directory} does not exist yet; the first backup creates it",
        )
    if len(archives) < backup_lib.KEEP:
        return DoctorLine(
            "backup",
            DOCTOR_WARN,
            f"{len(archives)} of {backup_lib.KEEP} archive(s) in {directory}; "
            "a new install has none yet",
        )
    newest = archives[0]
    return DoctorLine(
        "backup",
        DOCTOR_OK,
        f"{len(archives)} archive(s) in {directory}, newest {newest.name} "
        f"({backup_lib.human_size(newest.size)})",
    )


def _doctor_disk(path: Optional[Path] = None, minimum: Optional[int] = None) -> DoctorLine:
    """Free space on the repo's filesystem, against the 1 GiB floor."""
    target = Path(path) if path is not None else REPO_ROOT
    need = DOCTOR_MIN_FREE_BYTES if minimum is None else int(minimum)
    try:
        usage = shutil.disk_usage(target)
    except OSError as exc:
        return DoctorLine("disk", DOCTOR_WARN, f"not checked: {exc}")
    if usage.free < need:
        return DoctorLine(
            "disk",
            DOCTOR_FAIL,
            f"{backup_lib.human_size(usage.free)} free on {target} — free space; "
            f"the console needs {backup_lib.human_size(need)}",
        )
    return DoctorLine(
        "disk", DOCTOR_OK, f"{backup_lib.human_size(usage.free)} free on {target}"
    )


def doctor_lines() -> list[DoctorLine]:
    """Run the six checks in order; each one answers independently."""
    mongo = _doctor_mongo()
    mongo_ok = mongo.status == DOCTOR_OK
    return [
        mongo,
        _doctor_schema(mongo_ok),
        _doctor_app(),
        _doctor_worker(mongo_ok),
        _doctor_backup(),
        _doctor_disk(),
    ]


def cmd_doctor(args: argparse.Namespace) -> int:
    """One status line per check on stdout; exit 1 when any check is ``fail``."""
    lines = doctor_lines()
    for line in lines:
        print(f"{line.status:<4}  {line.name:<6}  {line.detail}")
    return 1 if any(line.status == DOCTOR_FAIL for line in lines) else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m sgc.cli", description=__doc__)
    parser.add_argument("--version", action="version", version=f"sgc {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    ping_parser = sub.add_parser("ping", help="test connection and schema")
    ping_parser.add_argument("--verbose", action="store_true")
    ping_parser.set_defaults(func=cmd_ping)

    stats_parser = sub.add_parser("stats", help="document counts per collection")
    stats_parser.add_argument("--json", action="store_true")
    stats_parser.set_defaults(func=cmd_stats)

    schema = sub.add_parser("schema", help="apply/check/drop the collection schema")
    schema_sub = schema.add_subparsers(dest="schema_command", required=True)
    apply_parser = schema_sub.add_parser("apply", help="create collections and indexes")
    apply_parser.add_argument("--no-validators", action="store_true")
    apply_parser.add_argument("--strict", action="store_true")
    apply_parser.set_defaults(func=cmd_schema_apply)
    check_parser = schema_sub.add_parser("check", help="compare live schema to schema.py")
    check_parser.add_argument("--json", action="store_true")
    check_parser.set_defaults(func=cmd_schema_check)
    drop_parser = schema_sub.add_parser("drop", help="drop all collections (test DB only)")
    drop_parser.add_argument("--yes", action="store_true")
    drop_parser.set_defaults(func=cmd_schema_drop)

    get_parser = sub.add_parser("get", help="fetch one document")
    get_parser.add_argument("collection")
    get_parser.add_argument("identifier", help="ObjectId or the collection's natural key")
    get_parser.add_argument("--json", action="store_true")
    get_parser.set_defaults(func=cmd_get)

    query_parser = sub.add_parser("query", help="query a collection")
    query_parser.add_argument("collection")
    query_parser.add_argument("--where", action="append", metavar="FIELD=VALUE")
    query_parser.add_argument("--limit", type=int, default=20)
    query_parser.add_argument("--json", action="store_true")
    query_parser.set_defaults(func=cmd_query)

    channel = sub.add_parser("channel", help="channel registry convenience commands")
    channel_sub = channel.add_subparsers(dest="channel_command", required=True)
    channel_list = channel_sub.add_parser("list", help="list channels")
    channel_list.add_argument("--campaign", default=VOLUNTEER_CAMPAIGN)
    channel_list.add_argument("--status")
    channel_list.add_argument("--platform")
    channel_list.add_argument("--json", action="store_true")
    channel_list.set_defaults(func=cmd_channel)
    channel_status = channel_sub.add_parser("set-status", help="set one channel status")
    channel_status.add_argument("channel_id")
    channel_status.add_argument("status")
    channel_status.add_argument("--note")
    channel_status.set_defaults(func=cmd_channel)
    channel_export = channel_sub.add_parser("export-copy", help="write .md copy exports")
    channel_export.add_argument("--all", action="store_true")
    channel_export.add_argument("--channel-id")
    channel_export.add_argument("--out")
    channel_export.add_argument("--campaign", default=VOLUNTEER_CAMPAIGN)
    channel_export.set_defaults(func=cmd_channel)

    campaign = sub.add_parser("campaign", help="campaign convenience commands")
    campaign_sub = campaign.add_subparsers(dest="campaign_command", required=True)
    campaign_list = campaign_sub.add_parser("list", help="list campaigns")
    campaign_list.add_argument("--status")
    campaign_list.add_argument("--json", action="store_true")
    campaign_list.set_defaults(func=cmd_campaign)

    forms = sub.add_parser("forms", help="sponsorship form commands")
    forms_sub = forms.add_subparsers(dest="forms_command", required=True)
    forms_list = forms_sub.add_parser("list", help="list forms")
    forms_list.add_argument("--status")
    forms_list.add_argument("--json", action="store_true")
    forms_list.set_defaults(func=cmd_forms)
    forms_add = forms_sub.add_parser("add", help="add a form (replacement for the Forms tab)")
    forms_add.add_argument("--company", required=True)
    forms_add.add_argument("--url", required=True)
    forms_add.set_defaults(func=cmd_forms)

    org = sub.add_parser("org", help="organization commands")
    org_sub = org.add_subparsers(dest="org_command", required=True)
    org_note = org_sub.add_parser("note", help="append a note to an organization")
    org_note.add_argument("identifier", help="ObjectId or domain")
    org_note.add_argument("text")
    org_note.set_defaults(func=cmd_org)
    org_call = org_sub.add_parser("call", help="log a venue phone call")
    org_call.add_argument("identifier", help="ObjectId or domain")
    org_call.add_argument("--outcome", required=True,
                          choices=["voicemail", "spoke", "callback", "declined", "visit_scheduled"])
    org_call.add_argument("--note")
    org_call.add_argument("--duration", type=int)
    org_call.set_defaults(func=cmd_org)

    facts = sub.add_parser("facts", help="event facts file")
    facts_sub = facts.add_subparsers(dest="facts_command", required=True)
    facts_show = facts_sub.add_parser("show", help="print the validated facts.yaml")
    facts_show.set_defaults(func=cmd_facts)
    facts_publish = facts_sub.add_parser(
        "publish", help="write dist/facts.json for the WordPress theme"
    )
    facts_publish.set_defaults(func=cmd_facts)

    grants = sub.add_parser("grants", help="grant calendar commands")
    grants_sub = grants.add_subparsers(dest="grants_command", required=True)
    grants_seed = grants_sub.add_parser(
        "seed", help="insert the two TEEEM reporting obligations"
    )
    grants_seed.set_defaults(func=cmd_grants)

    ro_user = sub.add_parser(
        "ro-user", help="print the mongosh commands that create the sgc_ro user"
    )
    ro_user.set_defaults(func=cmd_ro_user)

    doctor = sub.add_parser(
        "doctor",
        help="check Mongo, schema, app, worker heartbeat, backups and disk space",
    )
    doctor.set_defaults(func=cmd_doctor)
    return parser


def main(argv: Optional[Iterable[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        return int(args.func(args))
    finally:
        reset_client()


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
