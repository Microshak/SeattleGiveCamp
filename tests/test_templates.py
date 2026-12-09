"""PRD 45 · campaign template tab, save/duplicate/preview routes.

Route tests use the offline ``FakeCampaignStore`` and a temporary template
directory (``SGC_TEMPLATES_DIR``); the delete test uses in-memory collections.
No test opens a database, the network, or writes to the real ``GMailer/email``.
"""

from __future__ import annotations

import re
import shutil
from copy import deepcopy
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Optional

import pytest
import yaml
from bson import ObjectId
from fastapi.testclient import TestClient

from app.campaign_stores import get_campaign_store
from app.main import create_app
from sgc import facts as facts_lib
from sgc import templates_store
from sgc.repo import campaigns as campaigns_repo
from sgc.repo import outreach as outreach_repo
from sgc.repo import runs as runs_repo
from sgc.repo import settings as settings_repo

REPO_ROOT = Path(__file__).resolve().parents[1]
FACTS_FIXTURE = Path(__file__).resolve().parent / "fixtures" / "facts.yaml"

TEMPLATE = """<!DOCTYPE html>
<html>
<head><meta charset="utf-8"><title>Volunteer info</title></head>
<body>
<p>Hi {{first_name}},</p>
<p><strong>When:</strong> {{event_dates}}<br>
<strong>Where:</strong> {{venue_line}}</p>
<p><a href="{{signup_link}}">Confirm you're coming</a></p>
<p><a href="{{unsubscribe_url}}">Unsubscribe</a></p>
</body>
</html>"""

AUDIENCE_ROWS = [
    {
        "kind": "person",
        "id": "p0001",
        "key": "person:p0001",
        "resolved": True,
        "name": "Aisha Okafor",
        "email": "aisha.o@example.test",
        "email_normalized": "aisha.o@example.test",
        "domain_field": "first_year",
        "domain_label": "First year",
        "domain_value": "2025",
        "skip": None,
        "skip_label": "",
    }
]


# ---------------------------------------------------------------------------
# Offline fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def template_dir(tmp_path, monkeypatch):
    """A disposable ``GMailer/email`` holding one merge-field template."""
    directory = tmp_path / "email"
    directory.mkdir()
    (directory / "university.html").write_text(TEMPLATE, encoding="utf-8")
    monkeypatch.setenv("SGC_TEMPLATES_DIR", str(directory))
    return directory


@pytest.fixture()
def facts_file(tmp_path, monkeypatch):
    """The fixture facts file (venue null, dates null) at a writable path."""
    target = tmp_path / "facts.yaml"
    shutil.copyfile(FACTS_FIXTURE, target)
    monkeypatch.setenv("SGC_FACTS_PATH", str(target))
    facts_lib.clear_cache()
    try:
        yield target
    finally:
        facts_lib.clear_cache()


@pytest.fixture()
def client(monkeypatch, campaign_store, template_dir, facts_file):
    monkeypatch.setenv("SGC_ENV", "test")
    application = create_app()
    application.dependency_overrides[get_campaign_store] = lambda: campaign_store
    with TestClient(application) as test_client:
        yield test_client


def bind(
    store,
    slug: str = "volunteers-2026",
    template_id: str = "university",
    subject: str = "Come volunteer",
) -> dict[str, Any]:
    """Bind a fixture campaign to the temporary template."""
    row = store._row(slug)
    row["template_id"] = template_id
    row["template_name"] = template_id
    row["email_defaults"] = {"subject": subject}
    return row


def tab(client, slug: str = "volunteers-2026") -> str:
    return client.get(f"/volunteers/campaigns/{slug}?tab=2").text


# ---------------------------------------------------------------------------
# §7.1 · the editor is a textarea and the preview is wired
# ---------------------------------------------------------------------------


def test_tab_two_renders_the_textarea_preview_and_checks(client, campaign_store):
    bind(campaign_store)
    campaign_store.audience_rows = AUDIENCE_ROWS
    body = tab(client)

    assert 'id="ct2" checked' in body
    assert '<textarea class="editor" name="html"' in body
    assert "Hi {{first_name}}" in body
    assert 'name="subject" form="template-save"' in body
    assert (
        'data-preview-url="/templates/university/preview?campaign=volunteers-2026"'
        in body
    )
    assert 'id="template-preview"' in body
    assert "as Aisha Okafor" in body
    assert "Uses {{venue_line}}" in body
    assert "Uses {{event_dates}}" in body
    assert "Unsubscribe link present." in body


def test_the_preview_script_debounces_inside_the_400ms_budget(monkeypatch):
    source = (REPO_ROOT / "app" / "static" / "console.js").read_text(encoding="utf-8")
    assert "setTimeout(update, PREVIEW_MS)" in source
    assert "data-preview-url" in source
    assert "frame.srcdoc = html" in source
    # The timer stops the debounce, the fetch and iframe swap still have to
    # finish inside the PRD's 400ms budget, so the constant must leave room.
    match = re.search(r"var PREVIEW_MS = (\d+);", source)
    assert match is not None
    assert int(match.group(1)) < 400
    body = Path(REPO_ROOT / "app" / "templates" / "campaigns" / "detail.html").read_text(
        encoding="utf-8"
    )
    assert "console.js" in body


def test_posting_the_editor_renders_unsaved_html(client, campaign_store, template_dir):
    bind(campaign_store)
    campaign_store.audience_rows = AUDIENCE_ROWS
    response = client.post(
        "/templates/university.html/preview?campaign=volunteers-2026",
        data={
            "campaign": "volunteers-2026",
            "html": "<p>Hi {{first_name}} — {{event_dates}} {{venue_line}}</p>",
        },
    )
    assert response.status_code == 200
    assert "Hi Aisha" in response.text
    assert "dates announced soon" in response.text
    assert "venue announced soon" in response.text
    # The live preview never writes the file.
    assert templates_store.read("university") == TEMPLATE


# ---------------------------------------------------------------------------
# §7.2 · preview with a real recipient and with facts.yaml
# ---------------------------------------------------------------------------


def test_preview_uses_the_first_recipient_and_the_facts(client, campaign_store):
    bind(campaign_store)
    campaign_store.audience_rows = AUDIENCE_ROWS
    response = client.get(
        "/templates/university.html/preview?campaign=volunteers-2026"
    )
    assert response.status_code == 200
    assert "Hi Aisha," in response.text
    assert "venue announced soon" in response.text
    assert "dates announced soon" in response.text
    assert "as Aisha Okafor" in response.text
    assert "mailto:facts@example.test?subject=unsubscribe" in response.text
    assert "{{venue_line}}" not in response.text
    assert "{{event_dates}}" not in response.text


def test_saving_a_venue_changes_the_next_preview_with_no_code_edit(
    client, campaign_store, facts_file
):
    bind(campaign_store)
    campaign_store.audience_rows = AUDIENCE_ROWS
    before = client.get(
        "/templates/university.html/preview?campaign=volunteers-2026"
    ).text
    assert "venue announced soon" in before

    payload = yaml.safe_load(facts_file.read_text(encoding="utf-8"))
    payload["event"]["venue"] = {
        "name": "Test Hall",
        "address": "1 Test Way",
        "city": "Testville",
        "state": "WA",
        "zip": "00000",
    }
    payload["event"]["dates"] = {
        "start": date(2031, 10, 15),
        "end": date(2031, 10, 17),
    }
    facts_lib.write_facts(payload, facts_file)

    after = client.get(
        "/templates/university.html/preview?campaign=volunteers-2026"
    ).text
    assert "venue announced soon" not in after
    assert "Test Hall, 1 Test Way, Testville, WA 00000" in after
    assert "October 15–17, 2031" in after


# ---------------------------------------------------------------------------
# §7.3–§7.5 · the checks the save screen shows
# ---------------------------------------------------------------------------


def test_a_literal_address_flips_the_check_to_error_naming_the_line(
    client, campaign_store
):
    bind(campaign_store)
    bad = TEMPLATE.replace("{{venue_line}}", "123 Main Street")
    response = client.post(
        "/templates/university/save",
        data={"html": bad, "campaign": "volunteers-2026"},
        follow_redirects=False,
    )
    assert response.status_code == 303
    page = tab(client)
    assert "hardcoded address" in page
    assert "123 Main Street" in page
    assert "Line 7" in page


def test_removing_unsubscribe_saves_but_shows_an_error(client, campaign_store):
    bind(campaign_store)
    bad = TEMPLATE.replace(
        '<p><a href="{{unsubscribe_url}}">Unsubscribe</a></p>', ""
    )
    response = client.post(
        "/templates/university/save",
        data={"html": bad, "campaign": "volunteers-2026"},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert templates_store.read("university") == bad
    page = tab(client)
    assert "No {{unsubscribe_url}}" in page
    assert "every recipient must be able to opt out" in page


def test_an_unknown_field_is_flagged_and_named(client, campaign_store):
    bind(campaign_store)
    bad = TEMPLATE.replace("{{first_name}}", "{{frist_name}}")
    client.post(
        "/templates/university/save",
        data={"html": bad, "campaign": "volunteers-2026"},
    )
    page = tab(client)
    assert "Unknown merge field" in page
    assert "{{frist_name}}" in page


# ---------------------------------------------------------------------------
# §7.6 · save writes the file and keeps every previous version
# ---------------------------------------------------------------------------


def test_saving_twice_leaves_two_timestamped_backups(
    client, campaign_store, template_dir
):
    bind(campaign_store)
    for html in ("<p>one</p>", "<p>two</p>"):
        response = client.post(
            "/templates/university/save",
            data={"html": html, "campaign": "volunteers-2026"},
            follow_redirects=False,
        )
        assert response.status_code == 303

    assert templates_store.read("university") == "<p>two</p>"
    backups = sorted((template_dir / ".bak").glob("university-*.html"))
    assert len(backups) == 2
    assert {path.read_text(encoding="utf-8") for path in backups} == {
        TEMPLATE,
        "<p>one</p>",
    }


def test_saving_the_subject_updates_this_campaign_only(client, campaign_store):
    bind(campaign_store, "volunteers-2026", subject="old subject")
    bind(campaign_store, "alumni-2026", subject="alumni subject")
    response = client.post(
        "/templates/university/save",
        data={
            "html": TEMPLATE,
            "campaign": "volunteers-2026",
            "subject": "new subject",
        },
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert (
        campaign_store._row("volunteers-2026")["email_defaults"]["subject"]
        == "new subject"
    )
    assert (
        campaign_store._row("alumni-2026")["email_defaults"]["subject"]
        == "alumni subject"
    )


def test_a_plain_text_sibling_turns_the_warning_into_ok(
    client, campaign_store, template_dir
):
    bind(campaign_store)
    (template_dir / "university.txt").write_text("Hi, when ...", encoding="utf-8")
    page = tab(client)
    assert "Plain-text alternative present." in page


# ---------------------------------------------------------------------------
# §7.7 · a shared template offers "duplicate first"
# ---------------------------------------------------------------------------


def test_a_shared_template_offers_duplicate_first(client, campaign_store):
    bind(campaign_store, "volunteers-2026")
    bind(campaign_store, "alumni-2026", subject="alumni subject")
    page = tab(client)
    assert "Used by 2 campaigns" in page
    assert "Duplicate first" in page


def test_duplicating_rebinds_only_this_campaign(client, campaign_store, template_dir):
    bind(campaign_store, "volunteers-2026")
    bind(campaign_store, "alumni-2026", subject="alumni subject")
    response = client.post(
        "/templates/university/duplicate",
        data={"campaign": "volunteers-2026"},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert "tab=2" in response.headers["location"]
    assert (template_dir / "university-copy.html").is_file()
    assert campaign_store._row("volunteers-2026")["template_id"] == "university-copy"
    assert campaign_store._row("alumni-2026")["template_id"] == "university"
    assert templates_store.read("university-copy") == TEMPLATE


def test_duplicate_without_a_campaign_only_copies_the_file(
    client, campaign_store, template_dir
):
    bind(campaign_store)
    response = client.post(
        "/templates/university/duplicate", data={}, follow_redirects=False
    )
    assert response.status_code == 303
    assert (template_dir / "university-copy.html").is_file()
    assert campaign_store._row("volunteers-2026")["template_id"] == "university"


# ---------------------------------------------------------------------------
# §7.8 · a traversal name is a 400 and touches nothing
# ---------------------------------------------------------------------------


def test_a_traversal_name_returns_400_and_touches_nothing(
    client, campaign_store, template_dir
):
    bind(campaign_store)
    before = sorted(str(path) for path in template_dir.rglob("*"))
    response = client.post(
        "/templates/..%2F..%2Fescape/save",
        data={"html": "<p>owned</p>", "campaign": "volunteers-2026"},
    )
    assert response.status_code == 400
    assert "not a template name" in response.text
    assert sorted(str(path) for path in template_dir.rglob("*")) == before
    assert not (template_dir.parent / "escape.html").exists()
    assert not (template_dir.parent.parent / "escape.html").exists()


def test_the_store_rejects_escaping_names(template_dir):
    for name in ("../escape", "a/b", "..", " "):
        with pytest.raises(templates_store.TemplateError) as raised:
            templates_store.normalize_name(name)
        assert raised.value.code == "invalid_name"


# ---------------------------------------------------------------------------
# Binding: the picker, the missing file and the unknown template
# ---------------------------------------------------------------------------


def test_bind_route_points_the_campaign_at_a_real_file(client, campaign_store):
    response = client.post(
        "/campaigns/alumni-2026/template",
        data={"template": "university"},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert campaign_store._row("alumni-2026")["template_id"] == "university"
    page = tab(client, "alumni-2026")
    assert '<textarea class="editor" name="html"' in page


def test_bind_an_unknown_template_is_a_422_and_changes_nothing(client, campaign_store):
    before = deepcopy(campaign_store._row("alumni-2026"))
    response = client.post(
        "/campaigns/alumni-2026/template",
        data={"template": "missing"},
    )
    assert response.status_code == 422
    assert "No template file is named missing.html" in response.text
    assert campaign_store._row("alumni-2026") == before


def test_a_bound_template_without_a_file_is_an_honest_state(
    client, campaign_store
):
    # The fixture row binds tpl-volunteer-info; no such file exists.
    body = tab(client)
    assert "tpl-volunteer-info — no file" in body
    assert "is bound, but" in body
    assert "<textarea" not in body


def test_a_campaign_with_no_template_is_a_deliberate_empty_state(client):
    body = tab(client, "student-groups")
    assert "No template is bound yet." in body
    assert "<textarea" not in body


def test_store_duplicate_suffixes_a_taken_copy(template_dir):
    assert templates_store.duplicate("university") == "university-copy"
    assert templates_store.duplicate("university") == "university-copy-2"


# ---------------------------------------------------------------------------
# PRD 43 §7.4 binding: deleting a campaign keeps the template and its file
# ---------------------------------------------------------------------------


def _dig(document: Any, path: str) -> Any:
    current = document
    for part in path.split("."):
        if not isinstance(current, dict):
            return None
        current = current.get(part)
    return current


def _matches(document: dict[str, Any], query: dict[str, Any]) -> bool:
    for key, expected in query.items():
        if key == "$or":
            return any(_matches(document, clause) for clause in expected)
        actual = _dig(document, key)
        if isinstance(expected, dict):
            if "$in" in expected and actual not in expected["$in"]:
                return False
            if "$ne" in expected and actual == expected["$ne"]:
                return False
        elif actual != expected:
            return False
    return True


class _MemoryCollection:
    """Only the operations the campaign/template delete path calls."""

    def __init__(self) -> None:
        self.documents: list[dict[str, Any]] = []

    def find_one(
        self, query: Optional[dict[str, Any]] = None, projection: Any = None
    ) -> Optional[dict[str, Any]]:
        for document in self.documents:
            if _matches(document, query or {}):
                return document
        return None

    def insert_one(self, document: dict[str, Any]) -> SimpleNamespace:
        stored = deepcopy(document)
        stored.setdefault("_id", ObjectId())
        self.documents.append(stored)
        return SimpleNamespace(inserted_id=stored["_id"])

    def update_one(
        self,
        query: dict[str, Any],
        update: dict[str, Any],
        upsert: bool = False,
    ) -> SimpleNamespace:
        for document in self.documents:
            if _matches(document, query):
                for key, value in update.get("$set", {}).items():
                    document[key] = value
                return SimpleNamespace(matched_count=1, upserted_id=None)
        if upsert:
            stored = dict(query)
            stored.update(update.get("$set", {}))
            stored.update(update.get("$setOnInsert", {}))
            stored.setdefault("_id", ObjectId())
            self.documents.append(stored)
            return SimpleNamespace(matched_count=0, upserted_id=stored["_id"])
        return SimpleNamespace(matched_count=0, upserted_id=None)

    def delete_one(self, query: dict[str, Any]) -> SimpleNamespace:
        for index, document in enumerate(self.documents):
            if _matches(document, query):
                del self.documents[index]
                return SimpleNamespace(deleted_count=1)
        return SimpleNamespace(deleted_count=0)

    def delete_many(self, query: dict[str, Any]) -> SimpleNamespace:
        before = len(self.documents)
        self.documents = [
            document for document in self.documents if not _matches(document, query)
        ]
        return SimpleNamespace(deleted_count=before - len(self.documents))

    def count_documents(self, query: dict[str, Any]) -> int:
        return sum(1 for document in self.documents if _matches(document, query))


def test_deleting_a_campaign_keeps_the_template_record_and_its_file(
    tmp_path, monkeypatch
):
    directory = tmp_path / "email"
    directory.mkdir()
    (directory / "university.html").write_text(TEMPLATE, encoding="utf-8")
    monkeypatch.setenv("SGC_TEMPLATES_DIR", str(directory))

    campaigns = _MemoryCollection()
    outreach = _MemoryCollection()
    runs = _MemoryCollection()
    settings = _MemoryCollection()
    monkeypatch.setattr(campaigns_repo, "_coll", lambda: campaigns)
    monkeypatch.setattr(outreach_repo, "_coll", lambda: outreach)
    monkeypatch.setattr(runs_repo, "_coll", lambda: runs)
    monkeypatch.setattr(settings_repo, "_coll", lambda: settings)

    campaigns_repo.create_campaign(
        {"slug": "volunteers-2026", "name": "2026 volunteers", "kind": "volunteer_recruitment"}
    )
    campaigns_repo.save_template_record(
        "university", "university", file="university.html"
    )
    campaigns_repo.set_template(
        "volunteers-2026", "university", "university", subject="Hello"
    )
    before = templates_store.read("university")

    result = campaigns_repo.delete_campaign("volunteers-2026", confirm=True)
    assert result["sends"] == 0
    assert campaigns_repo.get_campaign("volunteers-2026") is None

    # The template is a record in settings (the list:<id> precedent), not a
    # part of the campaign; the file is untouched.
    record = campaigns_repo.get_template_record("university")
    assert record is not None
    assert record["id"] == "university"
    assert record["file"] == "university.html"
    assert (directory / "university.html").is_file()
    assert templates_store.read("university") == before
    assert campaigns_repo.count_for_template("university") == 0
    assert settings.documents[0]["_id"] == "template:university"
