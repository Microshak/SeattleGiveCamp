"""PRD 53 · the read-only MCP door.

The tool list is enumerated from the real FastMCP server, and the two write
guards are exercised before any connection could be opened: ``get_db`` is
replaced with a function that fails the test if it is touched.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SERVER_PATH = ROOT / "mcp" / "sgc-mongo" / "server.py"

_SPEC = importlib.util.spec_from_file_location("sgc_mongo_server", SERVER_PATH)
assert _SPEC is not None and _SPEC.loader is not None
server = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(server)

EXPECTED_TOOLS = {"list_collections", "describe", "find", "aggregate", "count"}


class FakeCursor:
    def __init__(self, documents):
        self.documents = documents
        self._limit = len(documents)

    def sort(self, spec):
        return self

    def limit(self, count):
        self._limit = count
        return self

    def __iter__(self):
        return iter(self.documents[: self._limit])


class FakeCollection:
    def __init__(self, documents=None):
        self.documents = list(documents or [])
        self.last_limit = None
        self.last_max_time_ms = None

    def find(self, filter, projection):
        return FakeCursor(self.documents)

    def find_one(self):
        return self.documents[0] if self.documents else None

    def count_documents(self, filter):
        return len(self.documents)

    def aggregate(self, pipeline, maxTimeMS):
        self.last_max_time_ms = maxTimeMS
        return FakeCursor(self.documents)

    def index_information(self):
        return {
            "_id_": {"key": [("_id", 1)]},
            "ix_org_name": {"key": [("name_normalized", 1)]},
        }


class FakeDatabase:
    def __init__(self, collections):
        self.collections = collections

    def __getitem__(self, name):
        return self.collections[name]

    def list_collection_names(self):
        return list(self.collections)

    def command(self, name, **kwargs):
        return {
            "cursor": {
                "firstBatch": [
                    {
                        "name": "organizations",
                        "options": {
                            "validator": {
                                "$jsonSchema": {
                                    "properties": {
                                        "kind": {},
                                        "name": {},
                                        "pipeline": {},
                                    }
                                }
                            }
                        },
                    }
                ]
            }
        }


@pytest.fixture()
def fake_db(monkeypatch):
    database = FakeDatabase(
        {
            "organizations": FakeCollection(
                [{"_id": index, "kind": "nonprofit"} for index in range(600)]
            ),
            "outreach": FakeCollection([{"_id": 1, "status": "sent"}]),
        }
    )
    monkeypatch.setattr(server, "get_db", lambda: database)
    return database


# ---------------------------------------------------------------------------
# The tool list
# ---------------------------------------------------------------------------


def test_tool_list_is_exactly_the_five_read_tools():
    tools = asyncio.run(server.create_server().list_tools())
    names = {tool.name for tool in tools}
    assert names == EXPECTED_TOOLS
    assert set(server.TOOL_NAMES) == EXPECTED_TOOLS
    assert len(tools) == 5


def test_no_tool_name_contains_a_write_verb():
    joined = " ".join(EXPECTED_TOOLS).lower()
    for verb in ("insert", "update", "delete", "drop", "write", "replace", "create"):
        assert verb not in joined


def test_every_tool_is_annotated_read_only():
    tools = asyncio.run(server.create_server().list_tools())
    for tool in tools:
        assert tool.annotations is not None
        assert tool.annotations.readOnlyHint is True


# ---------------------------------------------------------------------------
# Startup and the list-tools flag
# ---------------------------------------------------------------------------


def test_server_refuses_to_start_without_the_ro_uri(monkeypatch, capsys):
    monkeypatch.delenv("SGC_RO_URI", raising=False)
    assert server.main([]) == 2
    error = capsys.readouterr().err
    assert "SGC_RO_URI" in error
    assert "sgc_ro" in error
    assert "ro-user" in error
    assert "Traceback" not in error


def test_list_tools_flag_needs_no_uri_or_connection(monkeypatch, capsys):
    monkeypatch.delenv("SGC_RO_URI", raising=False)
    assert server.main(["--list-tools"]) == 0
    output = capsys.readouterr().out
    for name in EXPECTED_TOOLS:
        assert re.search(rf"^{name}\s", output, re.MULTILINE)
    assert "aggregate" in output


# ---------------------------------------------------------------------------
# The write guards run before the database
# ---------------------------------------------------------------------------


def test_aggregate_rejects_out_and_merge_before_touching_the_database(monkeypatch):
    def must_not_connect():
        raise AssertionError("the database was touched before validation")

    monkeypatch.setattr(server, "get_db", must_not_connect)
    cases = (
        ([{"$out": "archived"}], "$out"),
        ([{"$merge": {"into": "archived"}}], "$merge"),
        ([{"$match": {}}, {"$facet": {"x": [{"$out": "archived"}]}}], "$out"),
    )
    for pipeline, marker in cases:
        with pytest.raises(server.ReadOnlyError) as caught:
            server.aggregate("organizations", pipeline)
        assert marker in str(caught.value)
        assert "read-only" in str(caught.value)


def test_aggregate_rejects_a_non_pipeline_before_touching_the_database(monkeypatch):
    monkeypatch.setattr(
        server,
        "get_db",
        lambda: (_ for _ in ()).throw(AssertionError("connected")),
    )
    with pytest.raises(server.QueryError):
        server.aggregate("organizations", {"$match": {}})


def test_aggregate_passes_the_time_limit_to_a_valid_pipeline(fake_db):
    result = server.aggregate("outreach", [{"$match": {}}])
    assert result["max_seconds"] == 10
    assert result["returned"] == 1
    assert fake_db.collections["outreach"].last_max_time_ms == 10_000


# ---------------------------------------------------------------------------
# find is capped and says so
# ---------------------------------------------------------------------------


def test_find_caps_at_five_hundred_and_reports_it(fake_db):
    result = server.find("organizations", limit=5000)
    assert result["returned"] == 500
    assert len(result["documents"]) == 500
    assert result["limit"] == 500
    assert result["max_documents"] == 500
    assert result["has_more"] is True
    assert result["truncated"] is True
    assert "500" in result["note"]


def test_find_under_the_cap_says_it_is_not_truncated(fake_db):
    result = server.find("outreach", limit=10)
    assert result["returned"] == 1
    assert result["max_documents"] == 500
    assert result["has_more"] is False
    assert result["truncated"] is False


def test_find_rejects_a_zero_limit(fake_db):
    with pytest.raises(server.QueryError):
        server.find("outreach", limit=0)


# ---------------------------------------------------------------------------
# The other read tools and the query log
# ---------------------------------------------------------------------------


def test_count_and_list_collections_and_describe_work(fake_db):
    assert server.count("organizations")["count"] == 600
    listed = server.list_collections()
    assert {item["name"] for item in listed} == {"organizations", "outreach"}
    assert listed[0]["sample"] is not None

    described = server.describe("organizations")
    assert described["fields"] == ["kind", "name", "pipeline"]
    assert {index["name"] for index in described["indexes"]} == {
        "_id_",
        "ix_org_name",
    }


def test_every_query_appends_shape_duration_and_row_count(
    fake_db, tmp_path, monkeypatch
):
    log = tmp_path / "state" / "queries.log"
    monkeypatch.setenv("SGC_MCP_LOG", str(log))

    server.find("outreach", filter={"status": "sent"}, limit=5)
    server.count("organizations", filter={"kind": "nonprofit"})

    lines = [json.loads(line) for line in log.read_text().splitlines()]
    assert len(lines) == 2
    first, second = lines
    assert first["tool"] == "find"
    assert first["collection"] == "outreach"
    assert first["rows"] == 1
    assert first["duration_ms"] >= 0
    assert "status" in first["shape"]
    assert second["tool"] == "count"
    assert second["rows"] == 1


def test_service_does_not_read_the_app_credentials():
    text = SERVER_PATH.read_text(encoding="utf-8")
    # The docstring may explain the rule; the code must not import the config
    # loader or name the app's URI variable at all.
    assert "import sgc" not in text
    assert "from sgc" not in text
    assert "load_settings" not in text
    assert "SGC_MONGODB_URI" not in text


# ---------------------------------------------------------------------------
# There is no write/restore path anywhere
# ---------------------------------------------------------------------------


def test_no_restore_word_outside_the_readme_sentence():
    for directory in (ROOT / "app", ROOT / "mcp"):
        for path in directory.rglob("*"):
            if not path.is_file() or path.name == "README.md":
                continue
            if path.suffix not in (".py", ".html", ".css", ".toml"):
                continue
            assert "restore" not in path.read_text(encoding="utf-8").lower(), path

    readme = (ROOT / "mcp" / "sgc-mongo" / "README.md").read_text(encoding="utf-8")
    assert "A restore is a terminal action" in readme
