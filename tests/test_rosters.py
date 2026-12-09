"""PRD 42 · rosters.

Everything here is offline: the routes are wired to the fake stores in
``tests/conftest.py`` and no test opens MongoDB.
"""

from __future__ import annotations

import re

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.roster_stores import (
    get_notes_store,
    get_organizations_store,
    get_people_store,
)
from app.rosters import render_markdown
from tests.conftest import (
    FIXTURES,
    FakeNotesStore,
    FakeOrganizationsStore,
    FakePeopleStore,
)


def make_client(
    people_store,
    organizations_store=None,
    notes_store=None,
) -> TestClient:
    application = create_app()
    application.dependency_overrides[get_people_store] = lambda: people_store
    application.dependency_overrides[get_organizations_store] = (
        lambda: organizations_store or FakeOrganizationsStore()
    )
    application.dependency_overrides[get_notes_store] = (
        lambda: notes_store or FakeNotesStore()
    )
    return TestClient(application)


@pytest.fixture()
def client(monkeypatch, people_store, organizations_store, notes_store):
    monkeypatch.setenv("SGC_ENV", "test")
    with make_client(people_store, organizations_store, notes_store) as test_client:
        yield test_client


def name_cells(body: str) -> int:
    return body.count('<td data-cell="name">')


# ---------------------------------------------------------------------------
# 7.1 / 7.2 · list, page, filter chips
# ---------------------------------------------------------------------------


def test_roster_pages_one_hundred_rows_with_the_real_total(client):
    body = client.get("/volunteers").text
    assert name_cells(body) == 100
    assert "1–100 of 250" in body
    assert "page 1 of 3" in body


def test_second_page_continues_the_same_roster(client):
    body = client.get("/volunteers?page=2").text
    assert name_cells(body) == 100
    assert "101–200 of 250" in body
    assert "page 2 of 3" in body
    assert 'href="/volunteers?page=1"' in body
    assert 'href="/volunteers?page=3"' in body


def test_count_chip_links_set_the_filter(client, people_store):
    body = client.get("/volunteers").text
    assert 'href="/volunteers?stage=volunteer"' in body
    assert 'href="/volunteers?stage=alumni"' in body
    stats = people_store.stats()

    volunteers = client.get("/volunteers?stage=volunteer").text
    assert f"of {stats['volunteers']}" in volunteers
    assert name_cells(volunteers) == min(100, stats["volunteers"])

    alumni = client.get("/volunteers?stage=alumni").text
    assert f"of {stats['alumni']}" in alumni
    assert name_cells(alumni) == min(100, stats["alumni"])


def test_search_sort_and_missing_email_filters(client):
    body = client.get("/volunteers?q=person001").text
    assert name_cells(body) == 1
    assert "person001@example.org" in body

    ordered = client.get("/volunteers?sort=name&dir=desc").text
    first = re.search(r'name="value" value="([^"]+)"', ordered)
    assert first is not None

    missing = client.get("/volunteers?missing=1").text
    assert f"of {5}" in missing
    assert "missing email only" in missing


# ---------------------------------------------------------------------------
# 7.3 / 7.4 / 7.5 · inline edit, progressive enhancement, validation
# ---------------------------------------------------------------------------


def test_inline_name_edit_returns_the_cell_and_persists(client, people_store):
    response = client.post(
        "/volunteers/p0001/field",
        data={"field": "name", "value": "Inline Edited"},
        headers={"X-Roster-Cell": "1"},
    )
    assert response.status_code == 200
    assert response.text.lstrip().startswith('<td data-cell="name">')
    assert "Inline Edited" in response.text
    assert "update name" in people_store.writes
    assert "Inline Edited" in client.get("/volunteers?q=Inline").text


def test_patch_returns_the_cell_fragment(client, people_store):
    response = client.patch(
        "/volunteers/p0003/field",
        data={"field": "name", "value": "Patched By Method"},
    )
    assert response.status_code == 200
    assert response.text.lstrip().startswith('<td data-cell="name">')
    assert "Patched By Method" in response.text
    assert people_store.get("p0003")["name"] == "Patched By Method"


def test_inline_edit_keeps_the_rest_of_the_page_when_javascript_is_off(client):
    response = client.post(
        "/volunteers/p0002/field",
        data={"field": "name", "value": "No Javascript", "next": "/volunteers"},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert response.headers["location"] == "/volunteers?saved=name"
    assert "No Javascript" in client.get("/volunteers?q=No Javascript").text


def test_invalid_stage_returns_422_and_keeps_the_old_value(client, people_store):
    before = people_store.get("p0001")
    response = client.post(
        "/volunteers/p0001/field",
        data={"field": "stage", "value": "NotAStage"},
    )
    assert response.status_code == 422
    assert "NotAStage" not in client.get("/volunteers?q=person001").text
    assert people_store.get("p0001")["stage"] == before["stage"]
    assert not people_store.writes


def test_invalid_stage_with_javascript_returns_the_old_cell(client):
    response = client.post(
        "/volunteers/p0001/field",
        data={"field": "stage", "value": "NotAStage"},
        headers={"X-Roster-Cell": "1"},
    )
    assert response.status_code == 422
    assert response.text.lstrip().startswith('<td data-cell="stage">')
    assert 'value="volunteer" selected' in response.text


def test_unknown_id_validates_the_value_before_looking_up_the_row(client):
    """The §8 curl: a bad value is 422 even for an id that does not exist."""
    invalid = client.post(
        "/volunteers/000000000000000000000000/field",
        data={"field": "stage", "value": "NotAStage"},
    )
    assert invalid.status_code == 422

    valid = client.post(
        "/volunteers/000000000000000000000000/field",
        data={"field": "name", "value": "Nobody"},
    )
    assert valid.status_code == 404


def test_unknown_field_is_422_even_with_javascript(client, people_store):
    response = client.post(
        "/volunteers/p0001/field",
        data={"field": "not_a_field", "value": "x"},
        headers={"X-Roster-Cell": "1"},
    )
    assert response.status_code == 422
    assert people_store.writes == []


def test_edit_rejects_an_invalid_email_and_year(client):
    bad_email = client.post(
        "/volunteers/p0001/field",
        data={"field": "email", "value": "not-an-email"},
    )
    assert bad_email.status_code == 422
    bad_year = client.post(
        "/volunteers/p0001/field",
        data={"field": "first_year", "value": "12"},
    )
    assert bad_year.status_code == 422


# ---------------------------------------------------------------------------
# add
# ---------------------------------------------------------------------------


def test_add_person_writes_one_row_and_returns_to_the_roster(
    client, people_store
):
    before = len(people_store.rows)
    response = client.post(
        "/volunteers",
        data={
            "name": "Added Person",
            "email": "added.person@example.org",
            "first_year": "2026",
            "stage": "volunteer",
        },
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert len(people_store.rows) == before + 1
    body = client.get("/volunteers?q=Added Person").text
    assert "Added Person" in body
    assert "added.person@example.org" in body


def test_add_person_requires_name_and_email(client, people_store):
    response = client.post(
        "/volunteers",
        data={"name": "", "email": "x@example.org"},
    )
    assert response.status_code == 422
    assert people_store.writes == []


# ---------------------------------------------------------------------------
# 7.6 · CSV import: mapping, dry run, apply, second import is a duplicate
# ---------------------------------------------------------------------------


IMPORT_CSV = (FIXTURES / "import_volunteers.csv").read_text()

IMPORT_MAP = {
    "map_name": "0",
    "map_email": "1",
    "map_first_year": "2",
    "map_stage": "3",
}


def test_csv_import_shows_the_diff_and_writes_nothing_until_apply(
    client, people_store
):
    response = client.post(
        "/volunteers/import",
        files={"file": ("people.csv", IMPORT_CSV.encode(), "text/csv")},
    )
    assert response.status_code == 200
    assert "1 new" in response.text
    assert "0 updated" in response.text
    assert "0 duplicate" in response.text
    assert "Apply 1 change" in response.text
    assert 'value="0" selected' in response.text  # the header was auto-mapped
    assert people_store.writes == []

    applied = client.post(
        "/volunteers/import/apply",
        data={"raw": IMPORT_CSV, **IMPORT_MAP},
        follow_redirects=False,
    )
    assert applied.status_code == 303
    assert "new=1" in applied.headers["location"]
    assert people_store.writes == ["add"]

    again = client.post(
        "/volunteers/import",
        files={"file": ("people.csv", IMPORT_CSV.encode(), "text/csv")},
    )
    assert again.status_code == 200
    assert "0 new" in again.text
    assert "0 updated" in again.text
    assert "1 duplicate" in again.text
    assert "Nothing to apply" in again.text
    assert people_store.writes == ["add"]


def test_csv_import_maps_first_and_last_name_columns(
    client, people_store
):
    csv_text = (FIXTURES / "import_volunteers_split.csv").read_text()
    response = client.post(
        "/volunteers/import",
        files={"file": ("split.csv", csv_text.encode(), "text/csv")},
    )
    assert response.status_code == 200
    assert "1 new" in response.text
    assert "Split Person" in response.text
    assert 'value="__first_last__" selected' in response.text


def test_csv_import_reports_bad_rows_and_writes_nothing(client, people_store):
    csv_text = (
        "name,email,stage\n"
        "Bad Stage,bad.stage@example.org,NotAStage\n"
        "Bad Email,not-an-email,volunteer\n"
    )
    response = client.post(
        "/volunteers/import",
        files={"file": ("bad.csv", csv_text.encode(), "text/csv")},
    )
    assert response.status_code == 200
    assert "2 rows with errors" in response.text
    assert "Apply 0 changes" in response.text
    assert people_store.writes == []


def test_csv_import_accepts_case_insensitive_enums(client, people_store):
    response = client.post(
        "/volunteers/import",
        files={
            "file": (
                "case.csv",
                b"name,email,stage\n"
                b"Case Person,case.person@example.org,Volunteer\n",
                "text/csv",
            )
        },
    )
    assert response.status_code == 200
    assert "1 new" in response.text
    assert people_store.writes == []


def test_import_needs_a_file(client):
    response = client.post("/volunteers/import", data={})
    assert response.status_code == 400
    assert "Choose a CSV file to import." in response.text


# ---------------------------------------------------------------------------
# 7.7 · nonprofits: paging and the state filter
# ---------------------------------------------------------------------------


def test_nonprofits_page_through_the_whole_list(client):
    first = client.get("/nonprofits").text
    assert name_cells(first) == 100
    assert "1–100 of 250" in first
    assert "page 1 of 3" in first

    last = client.get("/nonprofits?page=3").text
    assert name_cells(last) == 50
    assert "201–250 of 250" in last


def test_oregon_filter_reaches_only_oregon_rows(client, organizations_store):
    expected = sum(1 for row in organizations_store.rows if row["state"] == "OR")
    assert expected > 0
    body = client.get("/nonprofits?state=OR").text
    assert name_cells(body) == expected
    assert f"1–{expected} of {expected}" in body
    assert "Portland" in body or "Vancouver" in body
    assert "Spokane" not in body


def test_contacted_filter_matches_the_stats(client, organizations_store):
    stats = organizations_store.stats()
    body = client.get("/nonprofits?contacted=1").text
    assert f"of {stats['contacted']}" in body
    assert f"Contacted</div>\n    <div class=\"v\">{stats['contacted']}" in body

    body = client.get("/nonprofits?contacted=0").text
    assert f"of {stats['not_contacted']}" in body


def test_nonprofit_edits_validate_the_irs_enum(client, organizations_store):
    response = client.post(
        "/nonprofits/o0001/field",
        data={"field": "irs_status", "value": "NotAStatus"},
    )
    assert response.status_code == 422
    assert organizations_store.writes == []

    good = client.post(
        "/nonprofits/o0001/field",
        data={"field": "city", "value": "Tacoma"},
        headers={"X-Roster-Cell": "1"},
    )
    assert good.status_code == 200
    assert "Tacoma" in good.text
    assert "update city" in organizations_store.writes


def test_nonprofit_csv_import_dry_run_and_apply(client, organizations_store):
    csv_text = (FIXTURES / "import_nonprofits.csv").read_text()
    preview = client.post(
        "/nonprofits/import",
        files={"file": ("orgs.csv", csv_text.encode(), "text/csv")},
    )
    assert "2 new" in preview.text
    assert organizations_store.writes == []
    applied = client.post(
        "/nonprofits/import/apply",
        data={
            "raw": csv_text,
            "map_name": "0",
            "map_city": "1",
            "map_email": "2",
            "map_irs_status": "3",
        },
        follow_redirects=False,
    )
    assert applied.status_code == 303
    assert "new=2" in applied.headers["location"]


# ---------------------------------------------------------------------------
# 7.8 · delete keeps the outreach ledger
# ---------------------------------------------------------------------------


def test_delete_confirm_lists_sends_and_deletes_only_the_person(monkeypatch):
    sends = {
        "p0001": [
            {
                "campaign": "alumni-2026",
                "channel": "email",
                "status": "sent",
                "when": "12 Sep",
            },
            {
                "campaign": "volunteer-2026",
                "channel": "email",
                "status": "sent",
                "when": "3 Dec",
            },
        ]
    }
    store = FakePeopleStore(sends=sends)
    monkeypatch.setenv("SGC_ENV", "test")
    with make_client(store) as test_client:
        confirm = test_client.get("/volunteers/p0001/delete")
        assert confirm.status_code == 200
        assert "alumni-2026" in confirm.text
        assert "volunteer-2026" in confirm.text
        assert "orphaned by design" in confirm.text
        assert "2 sends" in confirm.text

        response = test_client.post(
            "/volunteers/p0001/delete", follow_redirects=False
        )
        assert response.status_code == 303

    assert store.get("p0001") is None
    assert len(store.sends["p0001"]) == 2  # the ledger is untouched
    assert "delete" in store.writes


def test_delete_accepts_the_delete_method(monkeypatch):
    store = FakePeopleStore()
    monkeypatch.setenv("SGC_ENV", "test")
    with make_client(store) as test_client:
        response = test_client.delete("/volunteers/p0001", follow_redirects=False)
    assert response.status_code == 303
    assert store.get("p0001") is None


def test_org_delete_confirm_keeps_the_ledger(monkeypatch):
    store = FakeOrganizationsStore(
        sends={
            "o0001": [
                {
                    "campaign": "nonprofits-2026",
                    "channel": "email",
                    "status": "sent",
                    "when": "12 Sep",
                }
            ]
        }
    )
    monkeypatch.setenv("SGC_ENV", "test")
    with make_client(FakePeopleStore(), store) as test_client:
        confirm = test_client.get("/nonprofits/o0001/delete")
        assert confirm.status_code == 200
        assert "nonprofits-2026" in confirm.text
        assert "orphaned by design" in confirm.text
        response = test_client.post(
            "/nonprofits/o0001/delete", follow_redirects=False
        )
        assert response.status_code == 303
    assert store.get("o0001") is None
    assert len(store.sends["o0001"]) == 1


# ---------------------------------------------------------------------------
# 7.9 · empty database is a state, not a crash
# ---------------------------------------------------------------------------


def test_database_error_renders_a_note_not_a_500(monkeypatch):
    class BrokenStore(FakePeopleStore):
        def stats(self):
            raise RuntimeError("database is down")

    monkeypatch.setenv("SGC_ENV", "test")
    with make_client(BrokenStore()) as test_client:
        response = test_client.get("/volunteers")
    assert response.status_code == 200
    assert "Roster unavailable" in response.text
    assert "Nothing was changed." in response.text


def test_empty_roster_renders_the_empty_state(
    monkeypatch, empty_people_store, empty_organizations_store
):
    monkeypatch.setenv("SGC_ENV", "test")
    with make_client(empty_people_store, empty_organizations_store) as test_client:
        volunteers = test_client.get("/volunteers")
        assert volunteers.status_code == 200
        assert "No one on the roster yet. Import a CSV or add someone by hand." in (
            volunteers.text
        )
        nonprofits = test_client.get("/nonprofits")
        assert nonprofits.status_code == 200
        assert "No nonprofits on the roster yet." in nonprofits.text
        notes = test_client.get("/nonprofits/notes")
        assert notes.status_code == 200
        assert "No notes saved yet" in notes.text


# ---------------------------------------------------------------------------
# notes screen and the project's only JavaScript
# ---------------------------------------------------------------------------


def test_notes_page_reads_markdown_from_settings(
    monkeypatch, notes_store
):
    notes_store.content = "# Where it came from\n\nA `code` note."
    monkeypatch.setenv("SGC_ENV", "test")
    with make_client(FakePeopleStore(), FakeOrganizationsStore(), notes_store) as (
        test_client
    ):
        body = test_client.get("/nonprofits/notes").text
        assert "<h1>Where it came from</h1>" in body
        assert "<code>code</code>" in body
        assert "A `code` note." in body

        saved = test_client.post(
            "/nonprofits/notes",
            data={"value": "# Saved\n\nNew text."},
            follow_redirects=False,
        )
        assert saved.status_code == 303
        assert notes_store.saved == ["# Saved\n\nNew text."]
        assert "<h1>Saved</h1>" in test_client.get("/nonprofits/notes").text


def test_notes_markdown_escapes_raw_html():
    rendered = str(render_markdown("<script>alert(1)</script>"))
    assert "<script>" not in rendered
    assert "&lt;script&gt;" in rendered


def test_console_js_is_the_only_script_and_edits_on_enter_and_blur(client):
    body = client.get("/volunteers").text
    assert body.count("<script") == 1
    assert '<script src="/static/console.js" defer></script>' in body
    script = client.get("/static/console.js")
    assert script.status_code == 200
    assert script.headers["content-type"].startswith("text/javascript")
    source = script.text
    for marker in ('"keydown"', '"blur"', '"Enter"', "X-Roster-Cell", "2000"):
        assert marker in source


# ---------------------------------------------------------------------------
# The real store/repository write paths, against an injected stub collection.
# This is the "no live database" half of the write-path proof: the code under
# test is app/roster_stores.py and sgc/repo/*, not the route-level fake.
# ---------------------------------------------------------------------------


class StubCollection:
    def __init__(self, docs=None):
        self.docs = list(docs or [])

    @staticmethod
    def _values(document, path):
        parts = path.split(".")
        current = [document]
        for part in parts:
            found = []
            for item in current:
                if isinstance(item, dict) and part in item:
                    found.append(item[part])
                elif isinstance(item, list):
                    for element in item:
                        if isinstance(element, dict) and part in element:
                            found.append(element[part])
            current = found
            if not current:
                break
        return current

    def _matches(self, document, query):
        for key, expected in query.items():
            values = self._values(document, key)
            if isinstance(expected, dict) and "$in" in expected:
                if not any(value in expected["$in"] for value in values):
                    return False
                continue
            if expected not in values:
                return False
        return True

    @staticmethod
    def _set_path(document, path, value):
        parts = path.split(".")
        target = document
        for part in parts[:-1]:
            target = target.setdefault(part, {})
        target[parts[-1]] = value

    @staticmethod
    def _unset_path(document, path):
        parts = path.split(".")
        target = document
        for part in parts[:-1]:
            if not isinstance(target, dict) or part not in target:
                return
            target = target[part]
        if isinstance(target, dict):
            target.pop(parts[-1], None)

    def find_one(self, query, projection=None):
        for document in self.docs:
            if self._matches(document, query):
                return document
        return None

    def insert_one(self, document):
        if "_id" not in document:
            from bson import ObjectId

            document["_id"] = ObjectId()
        self.docs.append(document)

        class Result:
            inserted_id = document["_id"]

        return Result()

    def update_one(self, query, operation, **kwargs):
        for document in self.docs:
            if not self._matches(document, query):
                continue
            for key, value in (operation.get("$set") or {}).items():
                self._set_path(document, key, value)
            for key in operation.get("$unset") or {}:
                self._unset_path(document, key)
            return type("Result", (), {"matched_count": 1, "modified_count": 1})()
        return type("Result", (), {"matched_count": 0, "modified_count": 0})()

    def delete_one(self, query):
        for index, document in enumerate(self.docs):
            if self._matches(document, query):
                del self.docs[index]
                return type("Result", (), {"deleted_count": 1})()
        return type("Result", (), {"deleted_count": 0})()


class StubDatabase:
    def __init__(self):
        self.collections = {
            name: StubCollection()
            for name in (
                "people",
                "organizations",
                "outreach",
                "campaigns",
                "settings",
            )
        }

    def __getitem__(self, name):
        return self.collections[name]


@pytest.fixture()
def stub_db(monkeypatch):
    from sgc.repo import (
        campaigns as campaigns_repo,
        organizations as organizations_repo,
        outreach as outreach_repo,
        people as people_repo,
        settings as settings_repo,
    )

    database = StubDatabase()
    for module in (
        campaigns_repo,
        organizations_repo,
        outreach_repo,
        people_repo,
        settings_repo,
    ):
        monkeypatch.setattr(module, "get_db", lambda database=database: database)
    return database


def _person_doc(name="Stub Person", email="stub.person@example.org"):
    from datetime import datetime, timezone

    from bson import ObjectId

    now = datetime.now(timezone.utc)
    return {
        "_id": ObjectId(),
        "name": {"full": name},
        "name_normalized": name.lower(),
        "dedupe_key": f"{name.lower()}|{email}",
        "emails": [
            {
                "address": email,
                "address_normalized": email,
                "status": "unverified",
                "source": "test",
            }
        ],
        "roles": ["alumni"],
        "attributes": {},
        "created_at": now,
        "updated_at": now,
        "schema_version": 1,
    }


def _org_doc(name="Stub Nonprofit", email="stub.nonprofit@example.org"):
    from datetime import datetime, timezone

    from bson import ObjectId

    now = datetime.now(timezone.utc)
    return {
        "_id": ObjectId(),
        "kind": "nonprofit",
        "name": name,
        "name_normalized": name.lower(),
        "dedupe_key": f"nonprofit|{name.lower()}",
        "slug": "stub-nonprofit",
        "emails": [
            {
                "address": email,
                "address_normalized": email,
                "status": "unverified",
                "source": "test",
            }
        ],
        "address": {"city": "Seattle", "state": "WA"},
        "attributes": {"irs_status": "Active"},
        "pipeline": {},
        "created_at": now,
        "updated_at": now,
        "schema_version": 1,
    }


def test_real_people_store_updates_adds_and_deletes_on_the_stub(stub_db):
    from app.roster_stores import PeopleStore

    document = _person_doc()
    stub_db["people"].docs.append(document)
    store = PeopleStore()

    changed = store.update(str(document["_id"]), "stage", "volunteer")
    assert changed["stage"] == "volunteer"
    assert document["roles"] == ["volunteer"]

    store.update(str(document["_id"]), "first_year", 2026)
    assert document["attributes"]["first_year"] == 2026
    store.update(str(document["_id"]), "first_year", None)
    assert "first_year" not in document["attributes"]

    added = store.add(
        name="Inserted Person",
        email="inserted.person@example.org",
        first_year=2024,
        stage="volunteer",
    )
    assert added["name"] == "Inserted Person"
    assert len(stub_db["people"].docs) == 2

    assert store.delete(added["id"]) is True
    assert len(stub_db["people"].docs) == 1


def test_real_people_store_import_is_new_then_updated_then_duplicate(stub_db):
    from app.roster_stores import PeopleStore

    store = PeopleStore()
    record = {
        "row": 2,
        "name": "Imported Person",
        "email": "imported.person@example.org",
        "first_year": 2026,
        "stage": "volunteer",
    }
    assert store.apply_import(record) == "new"
    assert store.apply_import(record) == "duplicate"
    record = dict(record, name="Renamed Person")
    assert store.apply_import(record) == "updated"
    assert stub_db["people"].docs[0]["name"]["full"] == "Renamed Person"


def test_real_org_store_updates_adds_and_deletes_on_the_stub(stub_db):
    from app.roster_stores import OrganizationsStore

    document = _org_doc()
    stub_db["organizations"].docs.append(document)
    store = OrganizationsStore()

    store.update(str(document["_id"]), "city", "Tacoma")
    assert document["address"]["city"] == "Tacoma"
    store.update(str(document["_id"]), "irs_status", "Delinquent")
    assert document["attributes"]["irs_status"] == "Delinquent"

    added = store.add(
        name="Inserted Nonprofit",
        city="Portland",
        email="inserted.nonprofit@example.org",
        irs_status="Active",
    )
    assert added["name"] == "Inserted Nonprofit"
    assert store.delete(added["id"]) is True
    assert len(stub_db["organizations"].docs) == 1


def test_real_org_store_import_is_new_then_duplicate(stub_db):
    from app.roster_stores import OrganizationsStore

    store = OrganizationsStore()
    record = {
        "row": 2,
        "name": "Imported Nonprofit",
        "city": "Portland",
        "email": "imported.nonprofit@example.org",
        "irs_status": "Active",
    }
    assert store.apply_import(record) == "new"
    assert store.apply_import(record) == "duplicate"
    record = dict(record, city="Salem")
    assert store.apply_import(record) == "updated"
    assert stub_db["organizations"].docs[0]["address"]["city"] == "Salem"
