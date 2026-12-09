"""Data & backups screen.

PRD 53 ships two things on one page: the manual backup (a button, three kept
archives, and a visible destination) and the read-only ways to ask the data
questions (the ``sgc-mongo`` MCP server and the skill that calls it).  There is
deliberately no write-back path on this screen.

The screen reads document counts with the same :func:`sgc.schema.counts` helper
``python -m sgc.cli stats`` uses.  When MongoDB is stopped the counts render as
an honest dash and the backup half still works, because the archives are files.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlencode

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from app.templating import templates
from sgc import backup
from sgc.config import load_settings
from sgc.db import get_client
from sgc.schema import COLLECTIONS, counts

router = APIRouter()

#: The database read is a glance, not a query: fail quickly when it is down.
DATABASE_TIMEOUT_MS = 400

REPO_ROOT = Path(__file__).resolve().parents[2]
MCP_PYTHON = REPO_ROOT / ".venv" / "bin" / "python"
MCP_SERVER = REPO_ROOT / "mcp" / "sgc-mongo" / "server.py"

#: One line of human context per collection, kept next to the schema names.
COLLECTION_HOLDS: dict[str, str] = {
    "campaigns": "List, template and interval bindings",
    "organizations": "Nonprofits, sponsors, colleges, venues — one record, kinded",
    "people": "Volunteers, alumni, contacts — roles attach here",
    "outreach": "One row per send, with its event_key",
    "suppressions": "Hard bounces and unsubscribes",
    "channels": "Listings and communities, with their state",
    "forms": "Sponsorship forms and their submission state",
    "sponsorship_agreements": "What each sponsor was promised, and what is still owed",
    "runs": "What executed, when, how it ended",
    "settings": "Singleton settings values",
}

#: The mockup's question, and a second one the same read path answers.
MCP_EXAMPLES: tuple[dict[str, str], ...] = (
    {
        "question": "How many Oregon nonprofits have never been contacted?",
        "pipeline": """db.organizations.aggregate([
  { $match: { kind: "nonprofit", "address.state": "OR" } },
  { $lookup: { from: "outreach", localField: "_id",
               foreignField: "org_id", as: "sends" } },
  { $match: { sends: { $size: 0 } } },
  { $count: "never_contacted" }
])""",
    },
    {
        "question": "How many messages went out, and how many bounced?",
        "pipeline": """db.outreach.aggregate([
  { $group: { _id: "$status", n: { $sum: 1 } } },
  { $sort: { n: -1 } }
])""",
    },
)


def _database_snapshot() -> dict[str, Any]:
    """Read counts and on-disk size, or report the database as unavailable.

    The error text is fixed and never includes the URI: this screen is local,
    but there is no reason to put a connection string in a page.
    """
    empty = {
        "ok": False,
        "values": None,
        "size": None,
        "durations": {},
    }
    try:
        settings = load_settings()
        client = get_client(
            serverSelectionTimeoutMS=DATABASE_TIMEOUT_MS,
            connectTimeoutMS=DATABASE_TIMEOUT_MS,
        )
        database = client[settings.db_name]
        values = counts(database)
        stats = database.command("dbStats")
        durations = _backup_durations(database)
        return {
            "ok": True,
            "values": values,
            "size": int(stats.get("dataSize") or 0),
            "durations": durations,
        }
    except Exception:
        return empty


def _backup_durations(database: Any) -> dict[str, float]:
    """Map archive name to the seconds recorded in its ``runs`` row."""
    found: dict[str, float] = {}
    try:
        cursor = (
            database["runs"]
            .find(
                {"kind": "report", "params.source": "settings/data"},
                {"params": 1, "counts": 1},
            )
            .sort("started_at", -1)
            .limit(20)
        )
        for row in cursor:
            params = row.get("params") or {}
            recorded = row.get("counts") or {}
            name = params.get("archive")
            seconds = recorded.get("seconds")
            if name and isinstance(seconds, (int, float)) and name not in found:
                found[str(name)] = float(seconds)
    except Exception:
        return {}
    return found


def _format_seconds(value: float) -> str:
    if value < 1:
        return f"{value:.1f} s"
    return f"{value:.0f} s"


def _inventory(values: Optional[dict[str, int]]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for name, spec in COLLECTIONS.items():
        rows.append(
            {
                "name": name,
                "count": values.get(name) if values is not None else None,
                "indexes": len(spec.indexes),
                "holds": COLLECTION_HOLDS.get(name, ""),
            }
        )
    return rows


def _context(
    *,
    error: Optional[str] = None,
    busy: bool = False,
    backed_up: Optional[str] = None,
    seconds: Optional[str] = None,
) -> dict[str, Any]:
    snapshot = _database_snapshot()
    archives = backup.list_backups()
    durations = snapshot["durations"]
    items: list[dict[str, Any]] = []
    for item in archives:
        recorded = durations.get(item.name)
        items.append(
            {
                "name": item.name,
                "path": str(item.path),
                "size": backup.human_size(item.size),
                "when": item.when.strftime("%d %b %H:%M"),
                "took": _format_seconds(recorded) if recorded is not None else "—",
            }
        )

    last = archives[0] if archives else None
    kept = len(archives)
    on_disk = sum(item.size for item in archives)

    values = snapshot["values"]
    db_size = snapshot["size"]
    inventory = _inventory(values)
    if db_size is None:
        database_value = "—"
    else:
        database_value = backup.human_size(db_size)

    backed_up_item = (
        next((item for item in items if item["name"] == backed_up), None)
        if backed_up
        else None
    )
    backed_up_seconds: Optional[str] = None
    if backed_up_item is not None and seconds:
        try:
            backed_up_seconds = _format_seconds(float(seconds))
        except ValueError:
            backed_up_seconds = None

    return {
        "error": error,
        "busy": busy,
        "backed_up_item": backed_up_item,
        "backed_up_seconds": backed_up_seconds,
        "backup_path": str(backup.backup_dir()),
        "backups": items,
        "kept": kept,
        "keep": backup.KEEP,
        "on_disk": backup.human_size(on_disk),
        "last_backup": last.when.strftime("%d %b %H:%M") if last else "never",
        "last_detail": "manual only · gzip" if last else "nothing on disk yet",
        "database": database_value,
        "database_ok": snapshot["ok"],
        "database_error": (
            "MongoDB is not reachable from this console right now, so the "
            "document counts below are blank. Backups still read the files on disk."
            if not snapshot["ok"]
            else None
        ),
        "collection_count": len(COLLECTIONS),
        "index_count": sum(len(spec.indexes) for spec in COLLECTIONS.values()),
        "inventory": inventory,
        "inventory_total": sum(values.values()) if values is not None else None,
        "mcp_python": str(MCP_PYTHON),
        "mcp_server": str(MCP_SERVER),
        "mcp_examples": MCP_EXAMPLES,
        "active_nav": "settings.data",
        "crumbs": ["Settings", "Data & backups"],
    }


def _render(request: Request, *, status_code: int = 200, **extra: Any) -> HTMLResponse:
    return templates.TemplateResponse(
        request,
        "settings/data.html",
        _context(**extra),
        status_code=status_code,
    )


@router.get("/settings/data", response_class=HTMLResponse)
def data_screen(
    request: Request,
    backed_up: Optional[str] = None,
    seconds: Optional[str] = None,
) -> HTMLResponse:
    """Render the backup history and the read-only query panel."""
    return _render(request, backed_up=backed_up, seconds=seconds)


@router.post("/settings/data/backup", response_class=HTMLResponse)
def run_backup_now(request: Request) -> Response:
    """Run one backup synchronously, then redirect with its result."""
    try:
        result = backup.run_backup()
    except backup.BackupBusy as exc:
        return _render(request, status_code=409, error=str(exc), busy=True)
    except backup.BackupError as exc:
        return _render(request, status_code=500, error=str(exc))

    backup.record_backup_run(result)
    query = urlencode(
        {
            "backed_up": result.path.name,
            "seconds": f"{result.seconds:.1f}",
        }
    )
    return RedirectResponse(url=f"/settings/data?{query}", status_code=303)
