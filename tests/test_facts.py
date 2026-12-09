"""PRD 41 · facts: one source of truth for the event.

Offline: every test uses a temporary directory and the fake fixture at
``tests/fixtures/facts.yaml``.  No test touches MongoDB or the network.
"""

from __future__ import annotations

import json
import os
import shutil
from datetime import date
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from app.main import create_app
from app.routes.settings import FIELD_USED_BY, _values_from_facts
from app.templating import templates
from sgc import cli
from sgc.facts import FactsError

from sgc import facts

REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURE = Path(__file__).resolve().parent / "fixtures" / "facts.yaml"


@pytest.fixture()
def facts_file(tmp_path, monkeypatch):
    target = tmp_path / "facts.yaml"
    shutil.copyfile(FIXTURE, target)
    monkeypatch.setenv("SGC_FACTS_PATH", str(target))
    facts.clear_cache()
    try:
        yield target
    finally:
        facts.clear_cache()


@pytest.fixture()
def client(facts_file, monkeypatch):
    monkeypatch.setenv("SGC_ENV", "test")
    with TestClient(create_app()) as test_client:
        yield test_client


def test_repo_facts_file_is_valid():
    loaded = facts.load_facts(REPO_ROOT / "facts.yaml")
    assert loaded.event.name
    assert loaded.event.year > 2000
    assert loaded.org.ein
    assert loaded.links.donate


def test_fixture_defaults_and_placeholders(facts_file):
    loaded = facts.load_facts()
    assert loaded.event.venue is None
    assert loaded.event.dates.start is None

    assert facts.venue_line() == "venue announced soon"
    assert facts.event_dates() == "dates announced soon"
    assert templates.env.from_string("{{ venue_line }}").render() == (
        "venue announced soon"
    )
    assert templates.env.from_string("{{ event_dates }}").render() == (
        "dates announced soon"
    )
    assert facts.event_year() == "2031"
    assert facts.donate_url() == "https://example.test/donate"
    assert facts.ein() == "00-0000000"
    assert facts.unsubscribe_line()
    for renderer in (
        facts.venue_line,
        facts.event_dates,
        facts.event_year,
        facts.donate_url,
        facts.unsubscribe_line,
        facts.ein,
    ):
        assert isinstance(renderer(), str)
        assert "None" not in renderer()


def test_placeholders_are_documented_constants(facts_file):
    assert facts.VENUE_PLACEHOLDER == "venue announced soon"
    assert facts.DATES_PLACEHOLDER == "dates announced soon"
    assert facts.YEAR_PLACEHOLDER == "year announced soon"


def test_renderer_truthiness_follows_the_rendered_value(facts_file):
    assert (
        templates.env.from_string(
            "{% if venue_line %}set{% else %}unset{% endif %}"
        ).render()
        == "set"
    )
    payload = facts.load_facts().model_dump(mode="python")
    payload["links"]["donate"] = ""
    facts.write_facts(payload, facts_file)
    assert facts.donate_url() == ""
    assert (
        templates.env.from_string(
            "{% if donate_url %}set{% else %}unset{% endif %}"
        ).render()
        == "unset"
    )


def test_loader_is_cached_until_the_file_changes(facts_file):
    first = facts.load_facts()
    assert facts.load_facts() is first

    payload = first.model_dump(mode="python")
    payload["event"]["name"] = "Renamed GiveCamp"
    facts_file.write_text(yaml.safe_dump(payload), encoding="utf-8")
    stat = facts_file.stat()
    os.utime(facts_file, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000))

    second = facts.load_facts()
    assert second is not first
    assert second.event.name == "Renamed GiveCamp"


def test_missing_key_names_the_key(tmp_path):
    target = tmp_path / "facts.yaml"
    target.write_text("event:\n  name: Broken\n", encoding="utf-8")
    with pytest.raises(FactsError) as caught:
        facts.load_facts(target)
    message = str(caught.value)
    assert "event.year" in message
    assert "Invalid" not in message  # YAML parsed; validation failed
    assert "Traceback" not in message


def test_invalid_yaml_is_a_readable_facts_error(tmp_path):
    target = tmp_path / "facts.yaml"
    target.write_text("event: [unclosed\n", encoding="utf-8")
    with pytest.raises(FactsError) as caught:
        facts.load_facts(target)
    message = str(caught.value)
    assert "invalid YAML" in message
    assert "line" in message


def test_missing_file_is_a_readable_facts_error(tmp_path):
    with pytest.raises(FactsError) as caught:
        facts.load_facts(tmp_path / "absent.yaml")
    assert "not found" in str(caught.value)


def test_venue_and_date_renderers_with_real_values(facts_file):
    payload = facts.load_facts().model_dump(mode="python")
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
    facts.write_facts(payload, facts_file)

    assert facts.venue_line() == "Test Hall, 1 Test Way, Testville, WA 00000"
    assert facts.event_dates() == "October 15–17, 2031"


def test_atomic_write_and_reload(facts_file):
    payload = facts.load_facts().model_dump(mode="python")
    payload["event"]["venue"] = {
        "name": "Test Hall",
        "address": "",
        "city": "",
        "state": "",
        "zip": "",
    }
    written = facts.write_facts(payload, facts_file)

    assert written == facts_file
    assert facts.load_facts().event.venue.name == "Test Hall"
    assert facts.venue_line() == "Test Hall"
    assert "venue announced soon" not in facts.venue_line()


def test_atomic_write_leaves_the_original_on_failure(facts_file, monkeypatch):
    original = facts_file.read_text(encoding="utf-8")
    payload = facts.load_facts().model_dump(mode="python")
    payload["event"]["venue"] = {
        "name": "Broken Hall",
        "address": "",
        "city": "",
        "state": "",
        "zip": "",
    }

    def refuse_replace(source, destination):
        raise OSError("simulated crash between temp write and replace")

    monkeypatch.setattr(facts.os, "replace", refuse_replace)
    with pytest.raises(OSError):
        facts.write_facts(payload, facts_file)

    assert facts_file.read_text(encoding="utf-8") == original
    assert list(facts_file.parent.glob(".facts.yaml.*")) == []


def test_publish_writes_json_with_the_same_values(facts_file, tmp_path, monkeypatch):
    out = tmp_path / "dist" / "facts.json"
    monkeypatch.setattr(facts, "DIST_PATH", out)
    target = facts.publish_facts()

    assert target == out
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload == facts.load_facts().model_dump(mode="json")
    assert payload["event"]["dates"] == {"start": None, "end": None}
    assert payload["links"]["donate"] == "https://example.test/donate"


def test_cli_facts_show_and_publish(facts_file, tmp_path, monkeypatch, capsys):
    rc = cli.main(["facts", "show"])
    shown = capsys.readouterr()
    assert rc == 0
    assert "event:" in shown.out
    assert "year: 2031" in shown.out
    assert "venue: null" in shown.out

    out = tmp_path / "dist" / "facts.json"
    monkeypatch.setattr(facts, "DIST_PATH", out)
    rc = cli.main(["facts", "publish"])
    published = capsys.readouterr()
    assert rc == 0
    assert str(out) in published.out
    assert json.loads(out.read_text(encoding="utf-8"))["event"]["name"] == "Test GiveCamp"


def test_cli_facts_reports_a_bad_file_without_a_traceback(
    facts_file, capsys
):
    facts_file.write_text("event:\n  name: Broken\n", encoding="utf-8")
    facts.clear_cache()
    rc = cli.main(["facts", "show"])
    captured = capsys.readouterr()
    assert rc == 1
    assert "event.year" in captured.err
    assert "Traceback" not in captured.err


def test_facts_screen_renders_fields_used_by_and_publish_block(client):
    response = client.get("/settings/facts")
    assert response.status_code == 200
    body = response.text

    for marker in (
        "<h1>Facts</h1>",
        "facts.yaml · Event",
        "facts.yaml · Organization",
        "facts.yaml · Links &amp; contact",
        "facts.yaml · Sponsorship tiers",
        '<a class="nav-item active" href="/settings/facts">',
        "Used by:",
        "dist/facts.json",
        "python -m sgc.cli facts publish",
        "rsync → wp-host:/public_html/facts.json",
        "venue announced soon",
        "dates announced soon",
        "The venue is unset.",
    ):
        assert marker in body
    assert body.count("Used by:") >= len(FIELD_USED_BY)
    assert "name=\"venue_name\"" in body
    assert "name=\"start_date\"" in body


def test_saving_a_venue_changes_every_renderer_next_request(client, facts_file):
    response = client.post(
        "/settings/facts",
        data={
            "venue_name": "Test Venue",
            "venue_address": "1 Test Way",
            "venue_city": "Testville",
            "venue_state": "WA",
            "venue_zip": "00000",
        },
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert response.headers["location"] == "/settings/facts?saved=1"

    saved = facts.load_facts()
    assert saved.event.venue.name == "Test Venue"
    assert saved.org.ein == "00-0000000"  # untouched fields survive a partial POST
    assert (
        templates.env.from_string("{{ venue_line }}").render()
        == "Test Venue, 1 Test Way, Testville, WA 00000"
    )

    page = client.get("/settings/facts?saved=1")
    assert page.status_code == 200
    assert "Test Venue, 1 Test Way, Testville, WA 00000" in page.text
    assert "venue announced soon" not in page.text
    assert "The venue is set." in page.text
    assert "Saved." in page.text


def test_the_full_rendered_form_round_trips(client, facts_file):
    loaded = facts.load_facts()
    values = _values_from_facts(loaded)
    data = {key: value for key, value in values.items() if isinstance(value, str)}
    for index, tier in enumerate(values["tiers"]):
        data[f"tier_name_{index}"] = tier["name"]
        data[f"tier_amount_{index}"] = tier["amount"]
    data["venue_name"] = "Round Trip Hall"

    response = client.post(
        "/settings/facts", data=data, follow_redirects=False
    )
    assert response.status_code == 303
    saved = facts.load_facts()
    assert saved.event.venue.name == "Round Trip Hall"
    assert [tier.name for tier in saved.tiers] == ["Platinum", "Gold", "Silver"]


def test_saving_an_invalid_value_does_not_write(client, facts_file):
    original = facts_file.read_text(encoding="utf-8")
    response = client.post(
        "/settings/facts",
        data={"event_year": "not-a-year"},
        follow_redirects=False,
    )
    assert response.status_code == 400
    assert "Not saved." in response.text
    assert "event.year" in response.text
    assert facts_file.read_text(encoding="utf-8") == original


def test_malformed_facts_renders_a_styled_error_page(client, facts_file):
    facts_file.write_text("event:\n  name: Broken\n", encoding="utf-8")
    facts.clear_cache()

    response = client.get("/settings/facts")
    assert response.status_code == 500
    body = response.text
    assert "facts.yaml cannot be read" in body
    assert 'class="note bad"' in body
    assert "event.year" in body
    assert "Traceback" not in body
    assert "Field required" in body


def test_every_fact_field_has_a_used_by_line(client):
    body = client.get("/settings/facts").text
    for key, used_by in FIELD_USED_BY.items():
        assert used_by in body, key
    assert "Acknowledgment letters" in body
    assert "WordPress facts.json" in body
    assert "10 email templates" in body


def test_event_year_ein_and_donate_url_are_not_in_app_or_kernel_code():
    loaded = facts.load_facts(REPO_ROOT / "facts.yaml")
    needles = [str(loaded.event.year), loaded.org.ein, loaded.links.donate]
    targets = list((REPO_ROOT / "app").rglob("*.py"))
    targets += list((REPO_ROOT / "app").rglob("*.html"))
    targets += list((REPO_ROOT / "sgc").rglob("*.py"))
    # PRD 50 seeds TEEEM's two reporting obligations. Their year happens to
    # coincide with the event year, but they are grant deadlines, not event
    # facts: the CLI seed is the one file allowed to name them (the PRD requires
    # exactly those two rows). The EIN and donate URL are still checked there.
    seed = REPO_ROOT / "sgc" / "grants" / "seed.py"
    for path in targets:
        text = path.read_text(encoding="utf-8")
        for needle in needles:
            if path == seed and needle == str(loaded.event.year):
                continue
            assert needle not in text, f"{needle!r} hardcoded in {path}"
