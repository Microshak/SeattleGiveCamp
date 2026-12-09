"""PRD 52 · integrations.

Everything here is offline: page tests replace the registry with instant fake
checks, and the real checks run only with their network/DB seams stubbed.  The
slow-check test really does start a ten-second thread; it is a daemon, so the
pass is bounded by :func:`sgc.integrations.run_all` and pytest does not wait for
it at exit.
"""

from __future__ import annotations

import re
import smtplib
import time
from dataclasses import replace
from typing import Mapping

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from sgc import integrations
from sgc.integrations import CheckResult, Integration

#: The states the PRD records "at the time of writing".  This is a test
#: fixture, not shipped data: no route reads it.
DESIGN_STATES = {
    "gmail_smtp": "connected",
    "gmail_imap": "needs_attention",
    "email_monitor": "broken",
    "givebutter": "not_configured",
    "google_sheets": "retired",
    "chrome_cdp": "connected",
    "wordpress": "not_ours",
    "community_channels": "manual",
    "mongodb": "connected",
    "irs_eo": "manual",
    "stackshak_llm": "broken",
    "vision": "needs_attention",
    "searxng": "connected",
    "telegram": "connected",
    "microsoft_graph": "not_configured",
    "linkedin": "broken",
}


def _check_for(state: str, detail: str):
    def check() -> tuple[str, str]:
        return state, detail

    return check


def make_registry(
    states: Mapping[str, str] | None = None,
) -> tuple[Integration, ...]:
    """Replace every probe with an instant one returning *states*."""
    overrides: Mapping[str, str] = states or {}
    registry: list[Integration] = []
    for original in integrations.REGISTRY:
        state = overrides.get(original.key, "connected")
        registry.append(
            replace(
                original,
                check=_check_for(state, f"{original.name}: {state} detail"),
            )
        )
    return tuple(registry)


@pytest.fixture(autouse=True)
def clear_integration_cache():
    integrations.clear_cache()
    yield
    integrations.clear_cache()


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setenv("SGC_ENV", "test")
    with TestClient(create_app()) as test_client:
        yield test_client


def badge_count(body: str) -> int | None:
    """Return the Integrations sidebar badge, or ``None`` when absent."""
    nav = body.split('<nav class="nav">', 1)[1].split("</nav>", 1)[0]
    match = re.search(
        r'href="/settings/integrations">.*?<span class="count">(\d+)</span>',
        nav,
        re.S,
    )
    return int(match.group(1)) if match else None


def stat_values(body: str) -> dict[str, int]:
    return {
        label: int(value)
        for label, value in re.findall(
            r'<div class="k">([^<]+)</div>\s*<div class="v">(\d+)</div>',
            body,
        )
    }


def chip_counts(body: str) -> dict[str, int]:
    counts = {
        "connected": 0,
        "needs attention": 0,
        "broken": 0,
        "not configured": 0,
        "retired": 0,
        "manual": 0,
        "not ours": 0,
    }
    for label in re.findall(
        r'<span class="chip st-[a-z]+"><span class="d"></span>([^<]+)</span>',
        body,
    ):
        counts[label] += 1
    return counts


# ---------------------------------------------------------------------------
# Registry shape and state mapping.
# ---------------------------------------------------------------------------


def test_registry_has_sixteen_rows_in_six_categories():
    registry = integrations.registry()
    assert len(registry) == 16
    assert len({item.key for item in registry}) == 16
    assert tuple(dict.fromkeys(item.category for item in registry)) == (
        integrations.CATEGORIES
    )
    for item in registry:
        assert item.name
        assert item.purpose
        assert item.needs
        assert item.action
        assert callable(item.check)


def test_registry_rejects_unknown_categories_and_fixed_states():
    with pytest.raises(ValueError):
        Integration(
            key="odd",
            name="Odd",
            category="Nope",
            purpose="test",
            needs=(("needs", "nothing"),),
            check=lambda: ("connected", "ok"),
        )
    with pytest.raises(ValueError):
        integrations.fixed_state("connected", "not a deliberate state")


def test_check_results_must_use_the_declared_state_vocabulary():
    with pytest.raises(ValueError):
        CheckResult("green", "not a state")

    broken = Integration(
        key="odd",
        name="Odd",
        category="Email",
        purpose="test",
        needs=(("needs", "nothing"),),
        check=lambda: ("not-a-state", "x"),
    )
    result = integrations.run_check(broken)
    assert result.state == "broken"
    assert "unknown state" in result.detail

    def explode() -> tuple[str, str]:
        raise RuntimeError("probe failed")

    crashed = replace(broken, check=explode)
    result = integrations.run_check(crashed)
    assert result.state == "broken"
    assert "RuntimeError: probe failed" in result.detail


def test_summary_counts_match_the_states():
    results = {
        "a": CheckResult("connected"),
        "b": CheckResult("needs_attention"),
        "c": CheckResult("broken"),
        "d": CheckResult("not_configured"),
        "e": CheckResult("retired"),
        "f": CheckResult("manual"),
        "g": CheckResult("not_ours"),
    }
    summary = integrations.summarize(results)
    assert summary.total == 7
    assert summary.connected == 1
    assert summary.needs_attention == 1
    assert summary.broken == 1
    assert summary.not_configured == 1
    assert summary.retired == 1
    assert summary.manual == 1
    assert summary.not_ours == 1


# ---------------------------------------------------------------------------
# The real probes, with their seams stubbed.
# ---------------------------------------------------------------------------


def test_missing_model_directory_is_broken_and_names_the_path(
    tmp_path, monkeypatch
):
    missing = tmp_path / "Data2-not-mounted"
    monkeypatch.setenv("SGC_LLM_MODEL_DIR", str(missing))
    result = integrations.run_check(integrations.get("stackshak_llm"))
    assert result.state == "broken"
    assert str(missing) in result.detail


def test_vision_401_is_needs_attention(monkeypatch):
    monkeypatch.setattr(integrations, "_http_get", lambda url: (401, b""))
    result = integrations.run_check(integrations.get("vision"))
    assert result.state == "needs_attention"
    assert "requires an API key; clients send not-needed" in result.detail


def test_every_real_check_is_read_only(tmp_path, monkeypatch):
    kb = tmp_path / "kb"
    kb.mkdir()
    (kb / "general.md").write_text("# General\n")
    models = tmp_path / "Data2"
    models.mkdir()

    monkeypatch.setenv("SGC_LLM_MODEL_DIR", str(models))
    monkeypatch.setenv("SGC_EMAIL_MONITOR_KB", str(kb))
    monkeypatch.setenv("GIVEBUTTER_API_KEY", "fixture-key")
    monkeypatch.setenv("GRAPH_TENANT_ID", "fixture-tenant")
    monkeypatch.setenv("GRAPH_CLIENT_SECRET", "fixture-secret")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "fixture-token")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "fixture-chat")

    class FakeSMTP:
        def __init__(self, *args, **kwargs):
            pass

        def ehlo(self):
            return 250, b"ok"

        def quit(self):
            pass

    class FakeSocket:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(
        integrations.socket,
        "create_connection",
        lambda *args, **kwargs: FakeSocket(),
    )
    monkeypatch.setattr(integrations, "_http_get", lambda url: (200, b"{}"))
    monkeypatch.setattr(
        "sgc.db.ping",
        lambda: {
            "ok": True,
            "version": "8.0",
            "collections": 9,
            "error": None,
        },
    )
    monkeypatch.setattr(
        integrations.importlib.util,
        "find_spec",
        lambda name: object() if name == "selenium" else None,
    )

    def must_not_write(*args, **kwargs):
        raise AssertionError("a read-only check wrote to the repository")

    monkeypatch.setattr("sgc.repo.runs.start_run", must_not_write)
    monkeypatch.setattr("sgc.repo.runs.finish_run", must_not_write)
    monkeypatch.setattr("sgc.repo.settings.set_setting", must_not_write)

    results = integrations.run_all()
    assert len(results) == 16
    assert all(
        result.state in ("connected", "retired", "manual", "not_ours")
        for result in results.values()
    ), {key: value.state for key, value in results.items()}


def test_slow_check_is_bounded_by_the_timeout():
    def slow() -> tuple[str, str]:
        time.sleep(10)
        return "connected", "too late"

    integration = Integration(
        key="slow",
        name="Slow",
        category="Email",
        purpose="test",
        needs=(("needs", "nothing"),),
        check=slow,
    )
    started = time.perf_counter()
    results = integrations.run_all([integration], timeout=2.0)
    elapsed = time.perf_counter() - started
    assert elapsed < 5
    assert results["slow"].state == "broken"
    assert results["slow"].timed_out is True
    assert "timed out" in results["slow"].detail


# ---------------------------------------------------------------------------
# The page.
# ---------------------------------------------------------------------------


def test_page_lists_every_tile_grouped_with_matching_stats(
    client, monkeypatch
):
    monkeypatch.setattr(integrations, "REGISTRY", make_registry(DESIGN_STATES))
    body = client.get("/settings/integrations").text

    assert body.count('class="ltile itile') == 16
    assert body.count('class="mgroup"') == 6
    assert re.findall(r'<div class="mgh"><h2>([^<]+)</h2>', body) == [
        "Email",
        "Money",
        "Publishing &amp; recruiting",
        "Data",
        "Local AI",
        "Not wired up",
    ]

    stats = stat_values(body)
    assert stats == {
        "Connected": 5,
        "Needs attention": 2,
        "Broken": 3,
        "Not configured": 2,
    }
    chips = chip_counts(body)
    assert chips["connected"] == 5
    assert chips["needs attention"] == 2
    assert chips["broken"] == 3
    assert chips["not configured"] == 2
    assert chips["retired"] == 1
    assert chips["manual"] == 2
    assert chips["not ours"] == 1


def test_nav_badge_shows_broken_and_updates_after_test_all(client, monkeypatch):
    monkeypatch.setattr(integrations, "REGISTRY", make_registry(DESIGN_STATES))
    monkeypatch.setattr(
        "sgc.integrations.record_test_all", lambda results: "run-1"
    )
    body = client.get("/settings/integrations").text
    assert badge_count(body) == 3

    monkeypatch.setattr(integrations, "REGISTRY", make_registry())
    response = client.post("/settings/integrations/test-all")
    assert response.status_code == 200
    assert badge_count(response.text) == 0
    assert badge_count(client.get("/volunteers").text) == 0


def test_test_all_is_under_five_seconds_with_every_check_down(
    client, monkeypatch
):
    def slow() -> tuple[str, str]:
        time.sleep(10)
        return "connected", "too late"

    monkeypatch.setattr(
        integrations,
        "REGISTRY",
        tuple(
            replace(item, check=slow)
            for item in integrations.REGISTRY
        ),
    )
    monkeypatch.setattr(
        "sgc.integrations.record_test_all", lambda results: "run-1"
    )
    started = time.perf_counter()
    response = client.post("/settings/integrations/test-all")
    elapsed = time.perf_counter() - started
    assert response.status_code == 200
    assert elapsed < 5
    assert "timed out" in response.text
    assert stat_values(response.text)["Broken"] == 16


def test_test_all_records_one_run_row(monkeypatch):
    calls: list[tuple] = []
    import sgc.repo.runs as runs_repo

    monkeypatch.setattr(
        runs_repo,
        "start_run",
        lambda kind, params: calls.append(("start", kind, params)) or "run-1",
    )
    monkeypatch.setattr(
        runs_repo,
        "finish_run",
        lambda run_id, status, counts=None, error=None: calls.append(
            ("finish", run_id, status, counts)
        )
        or True,
    )
    results = {
        "a": CheckResult("broken", "x"),
        "b": CheckResult("connected", "y"),
    }
    assert integrations.record_test_all(results) == "run-1"
    assert [call[0] for call in calls] == ["start", "finish"]
    assert calls[0][1] == "report"
    assert calls[0][2]["source"] == "settings/integrations"
    assert calls[1][1] == "run-1"
    assert calls[1][2] == "partial"
    assert calls[1][3]["broken"] == 1


def test_one_tile_action_is_a_post_and_unknown_keys_404(client, monkeypatch):
    monkeypatch.setattr(integrations, "REGISTRY", make_registry(DESIGN_STATES))
    body = client.get("/settings/integrations").text
    # The assistant popover (PRD 54) is global chrome below </main>; keep these
    # block assertions about the page's own tiles only.
    page = body.split("</main>", 1)[0]
    blocks = re.split(r'(?=<div class="ltile itile)', page)[1:]
    assert len(blocks) == 16
    for block in blocks:
        key_match = re.search(r'data-integration="([^"]+)"', block)
        assert key_match is not None
        key = key_match.group(1)
        forms = re.findall(r"<form\b[^>]*>", block)
        assert len(forms) == 1, key
        assert 'method="post"' in forms[0], key
        assert f'action="/settings/integrations/{key}/test"' in forms[0]
        assert block.count("<button") == 1, key
        assert "method=\"get\"" not in block
        assert not re.search(r"<a\b", block), key

    checked = client.post("/settings/integrations/gmail_smtp/test")
    assert checked.status_code == 200
    assert "Gmail SMTP: connected." in checked.text
    assert client.post("/settings/integrations/nope/test").status_code == 404


def test_no_secret_value_is_rendered(client, monkeypatch, tmp_path):
    fixture = tmp_path / ".env"
    fixture.write_text("GMAIL_APP_PASSWORD=FixtureOnly@NotARealSecret-9\n")
    secret = fixture.read_text().split("=", 1)[1].strip()
    monkeypatch.setenv("GMAIL_APP_PASSWORD", secret)
    monkeypatch.setenv("GIVEBUTTER_API_KEY", secret)
    monkeypatch.setattr(integrations, "REGISTRY", make_registry(DESIGN_STATES))

    body = client.get("/settings/integrations").text
    assert secret not in body
    assert "<code>.env</code>" in body
    assert fixture.is_file()


def test_retired_is_deliberate_and_does_not_count_as_broken():
    sheets = integrations.get("google_sheets")
    assert sheets is not None
    result = integrations.run_check(sheets)
    assert result.state == "retired"
    assert integrations.summarize({sheets.key: result}).broken == 0

    marked = replace(
        integrations.get("stackshak_llm"),
        check=integrations.fixed_state("retired", "marked retired by an override"),
    )
    marked_result = integrations.run_check(marked)
    assert marked_result.state == "retired"
    assert integrations.summarize({marked.key: marked_result}).broken == 0
