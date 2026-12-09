#!/usr/bin/env python3
"""``sgc-mongo`` — a read-only MCP server over the local ``sgc`` MongoDB.

Five tools, all reads: ``list_collections``, ``describe``, ``find``,
``aggregate`` and ``count``.  The connection string comes only from
``SGC_RO_URI``; this module never imports :mod:`sgc.config` and never reads the
app's ``.env``.  The ``sgc_ro`` Mongo user has ``read`` on ``sgc`` and nothing
else, so the restriction lives in the database, not in a prompt.

``aggregate`` rejects ``$out`` and ``$merge`` before it touches a connection,
``find`` returns at most 500 documents, and every query is appended to
``~/.local/state/sgc-mcp/queries.log`` with its shape, duration and row count.

Run it over stdio::

    SGC_RO_URI="mongodb://sgc_ro:...@127.0.0.1:27017/sgc?authSource=sgc" \\
        .venv/bin/python mcp/sgc-mongo/server.py

``--list-tools`` prints the five tools and needs neither a URI nor the MCP SDK.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Optional
from urllib.parse import unquote, urlsplit

SERVER_NAME = "sgc-mongo"

#: A find can never return more than this, whatever the caller asks for.
MAX_FIND = 500

#: The server-side time limit for one aggregation, in milliseconds.
MAX_AGGREGATE_MS = 10_000

#: Only this user's connection string is read; the app's credentials never are.
RO_URI_ENV = "SGC_RO_URI"

#: Every query gets one JSON line here.  The override is for tests/tooling.
DEFAULT_QUERY_LOG = Path.home() / ".local" / "state" / "sgc-mcp" / "queries.log"

TOOL_SPECS: tuple[tuple[str, str], ...] = (
    (
        "list_collections",
        "List collections with document counts and one sample document.",
    ),
    ("describe", "Fields, validator and indexes for one collection."),
    ("find", "Filter, projection and sort; at most 500 documents."),
    ("aggregate", "Read-only pipeline; no $out, no $merge, 10 second limit."),
    ("count", "Filtered count without fetching documents."),
)

TOOL_NAMES: tuple[str, ...] = tuple(name for name, _ in TOOL_SPECS)


class ConfigError(RuntimeError):
    """The read-only connection string is missing or unusable."""


class QueryError(ValueError):
    """A tool argument is not acceptable for the read-only door."""


class ReadOnlyError(QueryError):
    """The query tried to write; rejected before reaching MongoDB."""


# ---------------------------------------------------------------------------
# Connection — SGC_RO_URI only, lazily, never printed
# ---------------------------------------------------------------------------

_CLIENT: Any = None
_CLIENT_URI: Optional[str] = None


def ro_uri() -> str:
    """Return ``SGC_RO_URI`` or explain, without leaking any other setting."""
    uri = os.environ.get(RO_URI_ENV, "").strip()
    if not uri:
        raise ConfigError(
            "SGC_RO_URI is not set. Create the read-only sgc_ro user first:\n"
            "  python -m sgc.cli ro-user\n"
            "copy the printed mongosh commands, then set SGC_RO_URI in the MCP "
            "client's environment (never point it at the app's own credentials)."
        )
    return uri


def database_name(uri: str) -> str:
    """The database named in the connection string, defaulting to ``sgc``."""
    try:
        path = unquote(urlsplit(uri).path).strip("/")
    except ValueError:
        return "sgc"
    return path.split("/", 1)[0] or "sgc"


def get_db() -> Any:
    """Open (once) and return the database behind ``SGC_RO_URI``."""
    global _CLIENT, _CLIENT_URI
    uri = ro_uri()
    if _CLIENT is None or _CLIENT_URI != uri:
        from pymongo import MongoClient

        _CLIENT = MongoClient(
            uri,
            serverSelectionTimeoutMS=5000,
            connectTimeoutMS=5000,
            socketTimeoutMS=MAX_AGGREGATE_MS + 5000,
            tz_aware=True,
            appname="sgc-mcp-ro",
        )
        _CLIENT_URI = uri
    return _CLIENT[database_name(uri)]


# ---------------------------------------------------------------------------
# Query log
# ---------------------------------------------------------------------------


def query_log_path() -> Path:
    """Where query lines go; ``SGC_MCP_LOG`` is a test/tooling override."""
    override = os.environ.get("SGC_MCP_LOG", "").strip()
    return Path(override).expanduser() if override else DEFAULT_QUERY_LOG


def _jsonable(value: Any) -> Any:
    """Turn BSON values (ObjectId, dates, bytes) into JSON-safe values."""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    isoformat = getattr(value, "isoformat", None)
    if callable(isoformat):
        try:
            return isoformat()
        except (TypeError, ValueError):
            pass
    return str(value)


def _shape(value: Any) -> str:
    """A bounded, log-safe rendering of the filter/pipeline."""
    try:
        text = json.dumps(_jsonable(value), sort_keys=True, ensure_ascii=False)
    except (TypeError, ValueError):
        text = repr(value)
    return text[:2000]


def _append_log(record: dict[str, Any]) -> None:
    try:
        path = query_log_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    except OSError:
        # Logging must never turn a read into a failure.
        pass


@contextlib.contextmanager
def _logged(tool: str, collection: str, shape: Any) -> Iterator[dict[str, int]]:
    """Time one tool call and append its log line on success or failure."""
    started = time.perf_counter()
    state = {"rows": 0}
    try:
        yield state
    except Exception as exc:
        _append_log(
            {
                "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "tool": tool,
                "collection": collection,
                "shape": _shape(shape),
                "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                "rows": state["rows"],
                "error": type(exc).__name__,
            }
        )
        raise
    _append_log(
        {
            "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "tool": tool,
            "collection": collection,
            "shape": _shape(shape),
            "duration_ms": round((time.perf_counter() - started) * 1000, 1),
            "rows": state["rows"],
        }
    )


# ---------------------------------------------------------------------------
# The five read tools
# ---------------------------------------------------------------------------


def list_collections() -> list[dict[str, Any]]:
    """List collections with document counts and one sample document."""
    with _logged("list_collections", "", {}) as state:
        database = get_db()
        names = sorted(database.list_collection_names())
        result: list[dict[str, Any]] = []
        for name in names:
            collection = database[name]
            sample = collection.find_one()
            result.append(
                {
                    "name": name,
                    "count": collection.count_documents({}),
                    "sample": _jsonable(sample),
                }
            )
        state["rows"] = len(result)
    return result


def describe(collection: str) -> dict[str, Any]:
    """Fields, validator and indexes for one collection."""
    with _logged("describe", collection, {}) as state:
        database = get_db()
        entries = database.command(
            "listCollections", filter={"name": collection}
        ).get("cursor", {}).get("firstBatch", [])
        options = entries[0].get("options", {}) if entries else {}
        validator = options.get("validator") or {}
        schema = validator.get("$jsonSchema") or {}
        properties = schema.get("properties") or {}
        indexes = []
        for name, info in database[collection].index_information().items():
            indexes.append(
                {
                    "name": name,
                    "keys": [[key, direction] for key, direction in info.get("key", [])],
                    "unique": bool(info.get("unique", False)),
                    "sparse": bool(info.get("sparse", False)),
                }
            )
        state["rows"] = len(indexes)
        return {
            "collection": collection,
            "exists": bool(entries),
            "fields": sorted(properties),
            "indexes": indexes,
            "validator": _jsonable(validator),
        }


def find(
    collection: str,
    filter: Optional[dict[str, Any]] = None,
    projection: Optional[dict[str, Any]] = None,
    sort: Optional[dict[str, int]] = None,
    limit: int = 100,
) -> dict[str, Any]:
    """Filter, projection and sort; at most 500 documents."""
    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
        raise QueryError("limit must be a whole number of at least 1")
    effective = min(limit, MAX_FIND)
    shape = {
        "filter": filter or {},
        "projection": projection,
        "sort": sort,
        "limit": limit,
    }
    with _logged("find", collection, shape) as state:
        cursor = get_db()[collection].find(filter or {}, projection or None)
        if sort:
            cursor = cursor.sort(
                list(sort.items()) if isinstance(sort, dict) else sort
            )
        documents = [_jsonable(doc) for doc in cursor.limit(effective + 1)]
        has_more = len(documents) > effective
        documents = documents[:effective]
        state["rows"] = len(documents)
    return {
        "collection": collection,
        "documents": documents,
        "returned": len(documents),
        "limit": effective,
        "max_documents": MAX_FIND,
        "has_more": has_more,
        "truncated": has_more,
        "note": (
            f"find returns at most {MAX_FIND} documents; narrow the filter or "
            "use count/aggregate for larger questions."
        ),
    }


def _reject_write_stages(node: Any) -> None:
    if isinstance(node, dict):
        for key, value in node.items():
            if key in ("$out", "$merge"):
                raise ReadOnlyError(
                    f"aggregate is read-only: {key} is not allowed. Use find or "
                    "count, or write through the console."
                )
            _reject_write_stages(value)
    elif isinstance(node, (list, tuple)):
        for item in node:
            _reject_write_stages(item)


def validate_pipeline(pipeline: Any) -> list[dict[str, Any]]:
    """Reject a bad or write-capable pipeline before any connection is opened."""
    if not isinstance(pipeline, list):
        raise QueryError("pipeline must be a list of aggregation stages")
    for stage in pipeline:
        if not isinstance(stage, dict):
            raise QueryError("each aggregation stage must be an object")
        _reject_write_stages(stage)
    return pipeline


def aggregate(
    collection: str,
    pipeline: list[dict[str, Any]],
) -> dict[str, Any]:
    """Read-only pipeline; no $out, no $merge, 10 second limit."""
    validate_pipeline(pipeline)
    with _logged("aggregate", collection, {"pipeline": pipeline}) as state:
        cursor = get_db()[collection].aggregate(
            list(pipeline), maxTimeMS=MAX_AGGREGATE_MS
        )
        documents = [_jsonable(doc) for doc in cursor]
        state["rows"] = len(documents)
    return {
        "collection": collection,
        "documents": documents,
        "returned": len(documents),
        "max_seconds": MAX_AGGREGATE_MS / 1000,
        "note": "$out and $merge are rejected before the query runs.",
    }


def count(
    collection: str,
    filter: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Filtered count without fetching documents."""
    with _logged("count", collection, {"filter": filter or {}}) as state:
        total = get_db()[collection].count_documents(filter or {})
        state["rows"] = 1
    return {"collection": collection, "count": total, "filter": filter or {}}


_TOOLS = {
    "list_collections": list_collections,
    "describe": describe,
    "find": find,
    "aggregate": aggregate,
    "count": count,
}


# ---------------------------------------------------------------------------
# MCP wiring
# ---------------------------------------------------------------------------


def create_server() -> Any:
    """Build the FastMCP server; imported lazily so ``--list-tools`` is cheap."""
    from mcp.server.fastmcp import FastMCP
    from mcp.types import ToolAnnotations

    server = FastMCP(
        SERVER_NAME,
        instructions=(
            "Read-only access to the Seattle GiveCamp sgc database. Use the "
            "five read tools; there is no write tool and no data leaves this "
            "machine through this server."
        ),
    )
    for name, description in TOOL_SPECS:
        server.add_tool(
            _TOOLS[name],
            name=name,
            description=description,
            annotations=ToolAnnotations(readOnlyHint=True),
        )
    return server


def print_tools() -> None:
    for name, description in TOOL_SPECS:
        print(f"{name:18s} {description}")


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog=SERVER_NAME,
        description="Read-only MCP server for the Seattle GiveCamp sgc MongoDB.",
    )
    parser.add_argument(
        "--list-tools",
        action="store_true",
        help="print the five read tools and exit (no URI or SDK needed)",
    )
    args = parser.parse_args(argv)

    if args.list_tools:
        print_tools()
        return 0

    try:
        ro_uri()
    except ConfigError as exc:
        print(f"{SERVER_NAME}: {exc}", file=sys.stderr)
        return 2

    try:
        server = create_server()
    except ImportError:
        print(
            f"{SERVER_NAME}: the MCP SDK is not installed. Run this server with "
            "the repository's .venv (see mcp/sgc-mongo/README.md).",
            file=sys.stderr,
        )
        return 2

    asyncio.run(server.run_stdio_async())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
