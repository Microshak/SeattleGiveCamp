"""PRD 40 · console foundation.

These tests are offline: the shell renders with no database and no network.
The single ``sgc.repo`` import-path check uses the repository's ``live_available``
fixture, which skips when MongoDB is unreachable.
"""

from __future__ import annotations

import html
import re

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.roster_stores import (
    get_notes_store,
    get_organizations_store,
    get_people_store,
)
from app.settings import Settings
from app.templating import templates

EXPECTED_GROUPS = [
    (
        "Volunteers",
        ["Roster", "Campaigns", "Websites & listings", "Communities", "Report"],
    ),
    ("Nonprofits", ["Roster", "Campaigns", "Notes"]),
    ("Money", ["Campaigns", "Sponsors", "Grants"]),
    ("Event", ["Venues"]),
    ("Settings", ["Facts", "Integrations", "Data & backups"]),
]


def build_app(people_store, organizations_store, notes_store):
    """A console whose roster dependencies are offline fakes."""
    application = create_app()
    application.dependency_overrides[get_people_store] = lambda: people_store
    application.dependency_overrides[get_organizations_store] = (
        lambda: organizations_store
    )
    application.dependency_overrides[get_notes_store] = lambda: notes_store
    return application


@pytest.fixture()
def client(
    monkeypatch,
    empty_people_store,
    empty_organizations_store,
    empty_notes_store,
):
    monkeypatch.setenv("SGC_ENV", "test")
    application = build_app(
        empty_people_store, empty_organizations_store, empty_notes_store
    )
    with TestClient(application) as test_client:
        yield test_client


def nav_html(body: str) -> str:
    """Return only the rendered ``<nav class="nav">`` block."""
    return body.split('<nav class="nav">', 1)[1].split("</nav>", 1)[0]


def group_chunks(body: str) -> list[str]:
    """Split the rendered nav on its group headers."""
    return re.split(r'<div class="nav-group">', nav_html(body))[1:]


def test_root_redirects_to_volunteers(client):
    response = client.get("/", follow_redirects=False)
    assert response.status_code == 307
    assert response.headers["location"] == "/volunteers"


def test_roster_renders_in_the_console_shell(client):
    response = client.get("/volunteers")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    body = response.text
    for marker in (
        'class="app"',
        'class="ribbon"',
        'class="sidebar"',
        'class="brand"',
        'class="search"',
        'class="nav"',
        'class="sb-foot"',
        'class="topbar"',
        'class="crumbs"',
        'class="page"',
    ):
        assert marker in body
    assert "<title>Volunteers · GiveCamp Console</title>" in body
    assert "<h1>Volunteers</h1>" in body


def test_sidebar_has_five_groups_in_order(client):
    body = client.get("/volunteers").text
    assert body.count('class="nav-group"') == 5
    labels = re.findall(r'<div class="nav-group">([^<]+)</div>', body)
    assert labels == [label for label, _ in EXPECTED_GROUPS]


def test_sidebar_items_match_the_design_order(client):
    chunks = group_chunks(client.get("/volunteers").text)
    assert len(chunks) == 5
    for chunk, (label, expected_items) in zip(chunks, EXPECTED_GROUPS):
        assert chunk.startswith(label + "</div>")
        found = re.findall(
            r'<span class="ico">[^<]*</span>([^<]+)</(?:a|span)>', chunk
        )
        assert [html.unescape(item) for item in found] == expected_items


def test_unbuilt_items_are_spans_not_links(client):
    nav = nav_html(client.get("/volunteers").text)
    anchors = re.findall(r'<a class="nav-item[^"]*"[^>]*>(.*?)</a>', nav, re.S)
    assert len(anchors) == 12
    assert "Roster" in anchors[0]
    assert "Campaigns" in anchors[1]
    assert "Websites &amp; listings" in anchors[2]
    assert "Communities" in anchors[3]
    assert "Report" in anchors[4]
    assert "Roster" in anchors[5]
    assert "Notes" in anchors[6]
    assert "Sponsors" in anchors[7]
    assert "Grants" in anchors[8]
    assert "Facts" in anchors[9]
    assert "Integrations" in anchors[10]
    assert "Data &amp; backups" in anchors[11]
    assert nav.count('<span class="nav-item soon">') == 3
    assert '<a class="nav-item soon"' not in nav
    soon_labels = re.findall(
        r'<span class="nav-item soon"><span class="ico">[^<]*</span>([^<]+)</span>',
        nav,
    )
    assert len(soon_labels) == 3
    # Only the twelve built screens are links.
    assert [html.unescape(label) for label in soon_labels] == [
        "Campaigns",
        "Campaigns",
        "Venues",
    ]


def test_roster_link_is_active_on_the_roster_screen(client):
    nav = nav_html(client.get("/volunteers").text)
    assert '<a class="nav-item active" href="/volunteers">' in nav


def test_empty_roster_explains_itself(client):
    body = client.get("/volunteers").text
    assert "No one on the roster yet. Import a CSV or add someone by hand." in body
    assert '<div class="empty">' in body
    assert "<thead>" in body
    assert body.count("<tr") == 2  # header row plus the empty add row
    assert '<tr class="newrow" id="new-row">' in body
    assert "0 people" in body
    # Nothing from the mockup's sample dataset may leak onto the real screen.
    for sample in ("268", "Aisha", "sample data", "Design prototype"):
        assert sample not in body


def test_page_uses_the_local_stylesheet_only(client):
    body = client.get("/volunteers").text
    assert '<link rel="stylesheet" href="/static/console.css">' in body
    lowered = body.lower()
    assert "<style" not in lowered
    assert lowered.count("<script") == 1
    assert '<script src="/static/console.js" defer></script>' in body
    assert "http://" not in body
    assert "https://" not in body

    css = client.get("/static/console.css")
    assert css.status_code == 200
    assert css.headers["content-type"].startswith("text/css")
    assert "--teal:#00d084" in css.text
    assert ".nav-item.soon" in css.text
    assert ".empty" in css.text


def test_unknown_path_renders_a_styled_404(client):
    response = client.get("/nope")
    assert response.status_code == 404
    assert response.headers["content-type"].startswith("text/html")
    body = response.text
    assert "Page not found" in body
    assert "Back to the roster" in body
    assert 'class="note info"' in body
    assert 'class="ribbon"' in body
    assert 'class="sidebar"' in body
    assert 'class="topbar"' in body
    assert body.count('class="nav-group"') == 5
    assert "nav-item active" not in body


def test_extra_hosts_widen_the_guard_only_when_asked(monkeypatch):
    """SGC_EXTRA_HOSTS lets the TLS edge serve micros.local; unset changes nothing."""
    from app.middleware import allowed_hosts

    monkeypatch.delenv("SGC_EXTRA_HOSTS", raising=False)
    assert allowed_hosts() == frozenset({"127.0.0.1", "localhost", "[::1]"})

    monkeypatch.setenv("SGC_EXTRA_HOSTS", "micros.local")
    assert "micros.local" in allowed_hosts()
    assert "evil.example" not in allowed_hosts()

    # Ports, case and stray spaces are tolerated; anything else is still not.
    monkeypatch.setenv("SGC_EXTRA_HOSTS", " Micros.Local:8100 , other.local ")
    assert {"micros.local", "other.local"} <= allowed_hosts()


def test_evil_host_is_rejected(client):
    for host in ("evil.example", "evil.example:8100"):
        response = client.get("/volunteers", headers={"host": host})
        assert response.status_code == 400
        assert response.text == "Invalid Host header"


def test_loopback_hosts_are_allowed(
    monkeypatch, empty_people_store, empty_organizations_store, empty_notes_store
):
    monkeypatch.setenv("SGC_ENV", "test")
    application = build_app(
        empty_people_store, empty_organizations_store, empty_notes_store
    )
    with TestClient(application, base_url="http://127.0.0.1:8100") as test_client:
        assert test_client.get("/volunteers").status_code == 200
        assert test_client.get("/volunteers", headers={"host": "localhost"}).status_code == 200
        assert (
            test_client.get(
                "/volunteers", headers={"host": "127.0.0.1:8100"}
            ).status_code
            == 200
        )
        assert test_client.get("/volunteers", headers={"host": "[::1]"}).status_code == 200


def test_testserver_is_rejected_outside_the_test_environment(monkeypatch):
    monkeypatch.delenv("SGC_ENV", raising=False)
    with TestClient(create_app()) as test_client:
        assert test_client.get("/volunteers").status_code == 400


def test_settings_defaults_are_local():
    settings = Settings.from_env({})
    assert (settings.host, settings.port, settings.db_name) == (
        "127.0.0.1",
        8100,
        "sgc",
    )
    assert (settings.templates_dir / "base.html").is_file()
    assert (settings.static_dir / "console.css").is_file()


def test_settings_read_the_environment():
    settings = Settings.from_env(
        {"SGC_HOST": "localhost", "SGC_PORT": "8200", "SGC_DB": "sgc_test"}
    )
    assert settings.host == "localhost"
    assert settings.port == 8200
    assert settings.db_name == "sgc_test"


def test_settings_reject_a_bad_port():
    with pytest.raises(ValueError):
        Settings.from_env({"SGC_PORT": "not-a-port"})


def test_template_globals_expose_nav_chip_and_stat():
    groups = templates.env.globals["nav_groups"]()
    assert [group["label"] for group in groups] == [
        label for label, _ in EXPECTED_GROUPS
    ]
    soon = [
        item
        for group in groups
        for item in group["items"]
        if not item.get("href")
    ]
    assert len(soon) == 3
    assert len([item for group in groups for item in group["items"]]) == 15

    chip = str(templates.env.globals["chip"]("Registered", "blue"))
    assert chip == (
        '<span class="chip st-blue"><span class="d"></span>Registered</span>'
    )

    stat = str(
        templates.env.globals["stat"](
            "People on the roster", 0, "empty install", "good"
        )
    )
    assert 'class="stat good"' in stat
    assert '<div class="v">0</div>' in stat


def test_sgc_repo_import_path(live_available):
    import sgc.repo as repo

    assert repo.people is not None
