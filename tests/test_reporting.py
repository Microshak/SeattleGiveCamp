"""PRD 49 · the volunteer report.

Two halves: the pure aggregations in ``sgc.reporting`` (no database, no clock)
and the screen that renders them.  Everything is offline — the report store is
an in-memory fake built from ``tests/fixtures/volunteer_report_demo.json``,
which is a labelled synthetic demo dataset, not production data.
"""

from __future__ import annotations

import html
import json
import re
from collections import Counter
from datetime import date, datetime
from pathlib import Path
from typing import Any, Iterable, Mapping, Optional

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.routes.report import get_report_store
from app.roster_stores import get_people_store
from app.templating import templates
from sgc import facts as facts_lib
from sgc import reporting

FIXTURES = Path(__file__).resolve().parent / "fixtures"
DEMO = FIXTURES / "volunteer_report_demo.json"
FACTS_FIXTURE = FIXTURES / "facts.yaml"
REPORT_PATH = "/volunteers/report"
SENT = ("sent", "delivered", "replied")


# ---------------------------------------------------------------------------
# The demo dataset and the fake stores
# ---------------------------------------------------------------------------


def demo() -> dict[str, Any]:
    """The labelled synthetic dataset, as JSON."""
    return json.loads(DEMO.read_text(encoding="utf-8"))


def _at(value: Any) -> Optional[datetime]:
    return datetime.fromisoformat(value) if value else None


def _with_at(rows: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for row in rows:
        copy = dict(row)
        if "at" in copy:
            copy["at"] = _at(copy["at"])
        if "posted_at" in copy:
            copy["posted_at"] = _at(copy["posted_at"])
        out.append(copy)
    return out


def email_rows(rows: Iterable[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    return [row for row in rows if row.get("channel") == "email"]


def direct_counts(data: Mapping[str, Any]) -> dict[str, int]:
    """Count the fixture's rows without going through ``sgc.reporting``."""
    email = email_rows(data["outreach"])
    statuses = Counter(row["status"] for row in email)
    signups = [
        person
        for person in data["people"]
        if "volunteer" in person["roles"]
        and (person.get("attributes") or {}).get("ticket_type")
    ]
    channels = Counter(row["status"] for row in data["channels"])
    return {
        "sent": sum(statuses[status] for status in SENT),
        "delivered": statuses["delivered"],
        "replied": statuses["replied"],
        "bounced": statuses["bounced"],
        "failed": statuses["failed"],
        "queued": statuses["queued"],
        "email_rows": len(email),
        "templates": len({row["template"]["template_file"] for row in email}),
        "signups": len(signups),
        "channels": len(data["channels"]),
        "channels_done": channels["posted"] + channels["sent"],
        "channels_drafted": channels["drafted"] + channels["ready"],
        "channels_rejected": channels["rejected"],
        "suppressed": len(data["suppressions"]),
    }


class FakeReportStore:
    """Same method surface as ``app.routes.report.ReportStore``."""

    def __init__(self, data: Optional[Mapping[str, Any]] = None) -> None:
        self.data = dict(data) if data is not None else demo()

    def snapshot(self) -> dict[str, Any]:
        data = self.data
        people = list(data["people"])
        return {
            "outreach": _with_at(data["outreach"]),
            "people": people,
            "channels": _with_at(data["channels"]),
            "suppressions": _with_at(data["suppressions"]),
            "campaigns": data["campaigns"],
            "volunteer_count": sum(
                1 for person in people if "volunteer" in person["roles"]
            ),
        }


class EmptyReportStore(FakeReportStore):
    def __init__(self) -> None:
        super().__init__(
            {
                "_note": "empty state",
                "campaigns": [],
                "people": [],
                "outreach": [],
                "channels": [],
                "suppressions": [],
            }
        )


class DemoPeopleStore:
    """The roster read path, backed by the same demo people."""

    def __init__(self, data: Optional[Mapping[str, Any]] = None) -> None:
        self.rows = []
        for index, person in enumerate((data or demo())["people"], start=1):
            attributes = person.get("attributes") or {}
            self.rows.append(
                {
                    "id": f"p{index:04d}",
                    "name": (person.get("name") or {}).get("full", ""),
                    "email": (person.get("emails") or [{}])[0].get("address", ""),
                    "first_year": attributes.get("first_year", ""),
                    "stage": (person.get("roles") or [""])[0],
                    "roles": list(person.get("roles") or []),
                    "ticket": attributes.get("ticket_type", ""),
                }
            )

    def stats(self) -> dict[str, int]:
        return {
            "total": len(self.rows),
            "volunteers": sum(1 for row in self.rows if "volunteer" in row["roles"]),
            "alumni": sum(1 for row in self.rows if "alumni" in row["roles"]),
            "missing_email": sum(1 for row in self.rows if not row["email"]),
        }

    def years(self) -> list[int]:
        return sorted({row["first_year"] for row in self.rows if row["first_year"]})

    def list(
        self,
        *,
        q: str = "",
        stage: str = "",
        year: Optional[int] = None,
        missing_email: bool = False,
        ticket: Optional[list[str]] = None,
        ticket_present: bool = False,
        sort: str = "name",
        direction: str = "asc",
        page: int = 1,
        per_page: int = 100,
    ) -> tuple[list[dict[str, Any]], int]:
        rows = list(self.rows)
        if stage:
            rows = [row for row in rows if stage in row["roles"]]
        if ticket:
            wanted = {value.lower() for value in ticket}
            rows = [row for row in rows if row["ticket"].lower() in wanted]
        elif ticket_present:
            rows = [row for row in rows if row["ticket"]]
        return rows[:per_page], len(rows)

    def get(self, person_id: str) -> Optional[dict[str, Any]]:
        return next((row for row in self.rows if row["id"] == person_id), None)

    def references(self, person_id: str) -> dict[str, Any]:
        return {"campaigns": [], "sends": [], "send_count": 0, "shown": 0}


def build_client(
    monkeypatch,
    *,
    store: Optional[FakeReportStore] = None,
    people: Optional[DemoPeopleStore] = None,
) -> TestClient:
    monkeypatch.setenv("SGC_ENV", "test")
    application = create_app()
    application.dependency_overrides[get_report_store] = (
        lambda: store if store is not None else FakeReportStore()
    )
    application.dependency_overrides[get_people_store] = (
        lambda: people if people is not None else DemoPeopleStore()
    )
    return TestClient(application)


@pytest.fixture()
def facts_file(tmp_path, monkeypatch):
    """The shared fixture facts, copied so a test can set a target."""
    target = tmp_path / "facts.yaml"
    target.write_text(FACTS_FIXTURE.read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setenv("SGC_FACTS_PATH", str(target))
    facts_lib.clear_cache()
    try:
        yield target
    finally:
        facts_lib.clear_cache()


@pytest.fixture()
def client(facts_file, monkeypatch):
    with build_client(monkeypatch) as test_client:
        yield test_client


@pytest.fixture()
def empty_client(facts_file, monkeypatch):
    with build_client(
        monkeypatch, store=EmptyReportStore(), people=DemoPeopleStore({"_note": "", "people": []})
    ) as test_client:
        yield test_client


# ---------------------------------------------------------------------------
# Reading the rendered page
# ---------------------------------------------------------------------------


def stat_values(body: str, label: str) -> list[str]:
    """Every ``.stat`` value with this label, as plain text."""
    pattern = (
        r'<div class="k">' + re.escape(label) + r"</div>\s*<div class=\"v\">(.*?)</div>"
    )
    return [
        re.sub(r"<[^>]+>", "", value).strip()
        for value in re.findall(pattern, body, re.S)
    ]


def one_stat(body: str, label: str) -> str:
    values = stat_values(body, label)
    assert values, f"no stat card labelled {label!r}"
    assert len(set(values)) == 1, f"{label!r} disagrees with itself: {values}"
    return values[0]


def rows_card(body: str) -> str:
    """The rendered "rows behind this number" card."""
    marker = '<div class="card" id="rows"'
    assert marker in body, "no rows card on the page"
    return body.split(marker, 1)[1]


def numbers_with_thousands(value: int) -> set[str]:
    return {f"{value:,}", str(value)}


# ---------------------------------------------------------------------------
# Aggregations: zero rows, one row, a partial month, a bounce, an unsubscribe
# ---------------------------------------------------------------------------


def test_a_zero_row_overview_is_all_zeros_and_no_opened_number():
    summary = reporting.overview([])
    assert summary["total"] == 0
    assert summary["sent"] == 0
    assert summary["delivered"] == 0
    assert summary["replied"] == 0
    assert summary["bounced"] == 0
    assert summary["failed"] == 0
    assert summary["opened"] is None  # not zero: nobody measured
    assert summary["days"] == 0
    assert summary["first_day"] is None
    assert summary["reply_rate"] == 0.0
    assert summary["bounce_rate"] == 0.0
    assert reporting.daily_series([]) == []
    assert reporting.by_template([]) == []
    assert reporting.types([])["total"] == 0
    assert [row["count"] for row in reporting.types([])["rows"]] == [0, 0, 0, 0]
    assert reporting.signup_summary([])["days"] == 0
    chart = reporting.chart_for_series([])
    assert chart is None


def test_a_single_row_is_one_send_on_one_day():
    row = {
        "channel": "email",
        "status": "sent",
        "at": datetime(2026, 7, 1, 9, 30),
        "recipient": {"email_normalized": "one@example.test"},
        "template": {"template_file": "one.html"},
    }
    summary = reporting.overview([row])
    assert (summary["total"], summary["sent"], summary["days"]) == (1, 1, 1)
    series = reporting.daily_series([row])
    assert series == [{"date": date(2026, 7, 1), "count": 1}]
    by_template = reporting.by_template([row])
    assert len(by_template) == 1
    assert by_template[0]["sent"] == 1
    assert by_template[0]["label"] == "one.html"


def test_a_partial_month_keeps_its_quiet_days():
    rows = [
        {"channel": "email", "status": "sent", "at": datetime(2026, 7, 1, 8, 0)},
        {"channel": "email", "status": "sent", "at": datetime(2026, 7, 1, 9, 0)},
        {"channel": "email", "status": "sent", "at": datetime(2026, 7, 4, 9, 0)},
        {"channel": "email", "status": "sent", "at": None},  # cannot be placed
    ]
    series = reporting.daily_series(rows)
    assert [item["date"] for item in series] == [
        date(2026, 7, 1),
        date(2026, 7, 2),
        date(2026, 7, 3),
        date(2026, 7, 4),
    ]
    assert [item["count"] for item in series] == [2, 0, 0, 1]
    # The undated row is still counted in the totals; it just is not drawn.
    assert reporting.overview(rows)["sent"] == 4
    assert reporting.overview(rows)["days"] == 4


def test_a_bounce_is_not_a_send_and_the_rate_has_no_zero_division():
    bounced = {
        "channel": "email",
        "status": "bounced",
        "at": datetime(2026, 7, 2, 10, 0),
        "template": {"template_file": "bounce.html"},
    }
    summary = reporting.overview([bounced])
    assert summary["sent"] == 0
    assert summary["bounced"] == 1
    assert summary["bounce_rate"] == 0.0  # no division by zero
    by_template = reporting.by_template([bounced])
    assert by_template[0]["sent"] == 0
    assert by_template[0]["bounced"] == 1


def test_an_unsubscribe_mid_campaign_lands_on_the_campaign_that_caused_it():
    rows = [
        {
            "channel": "email",
            "status": "sent",
            "at": datetime(2026, 7, 1, 9, 0),
            "campaign_slug": "volunteer-2026",
            "recipient": {"email_normalized": "a@example.test"},
            "template": {"template_file": "volunteer.html"},
        },
        {
            "channel": "email",
            "status": "sent",
            "at": datetime(2026, 7, 2, 9, 0),
            "campaign_slug": "alumni-2026",
            "recipient": {"email_normalized": "b@example.test"},
            "template": {"template_file": "alumni.html"},
        },
    ]
    by_template = reporting.by_template(
        rows, unsubscribes={"volunteer-2026": 1}
    )
    volunteer = next(row for row in by_template if row["label"] == "volunteer.html")
    alumni = next(row for row in by_template if row["label"] == "alumni.html")
    assert (volunteer["unsubscribes"], volunteer["unsubscribe_rate"]) == (1, 100.0)
    assert (alumni["unsubscribes"], alumni["unsubscribe_rate"]) == (0, 0.0)


# ---------------------------------------------------------------------------
# Aggregations: signups and the ticket mix
# ---------------------------------------------------------------------------


def test_a_signup_needs_both_the_role_and_a_ticket_type():
    people = [
        {
            "name": {"full": "Ticket only"},
            "roles": ["alumni"],
            "attributes": {"ticket_type": "Designer"},
        },
        {
            "name": {"full": "Role only"},
            "roles": ["volunteer"],
            "attributes": {},
        },
        {
            "name": {"full": "Both"},
            "roles": ["volunteer"],
            "attributes": {"ticket_type": "pm", "signup_at": "2026-07-03"},
        },
    ]
    assert [person["name"]["full"] for person in reporting.signup_rows(people)] == [
        "Both"
    ]
    assert reporting.types(people)["total"] == 1
    assert reporting.types(people)["rows"][1]["count"] == 1  # PM alias resolved
    assert reporting.types(people)["undated"] == 0


def test_the_ticket_mix_counts_and_percentages_add_up_to_one_hundred():
    people = []
    for ticket, count in (
        ("Technical Volunteer", 25),
        ("Project Manager", 6),
        ("Non-technical Volunteer", 4),
        ("Designer", 3),
    ):
        for index in range(count):
            people.append(
                {
                    "name": {"full": f"{ticket} {index}"},
                    "roles": ["volunteer"],
                    "attributes": {"ticket_type": ticket},
                }
            )
    mix = reporting.types(people)
    assert mix["total"] == 38
    assert [row["count"] for row in mix["rows"]] == [25, 6, 4, 3]
    assert [row["percent"] for row in mix["rows"]] == [65.8, 15.8, 10.5, 7.9]
    assert abs(sum(row["percent"] for row in mix["rows"]) - 100.0) <= 0.1
    assert mix["rows"][0]["width"] == 100.0
    assert mix["rows"][3]["width"] == 12.0


def test_rounding_cannot_leave_the_percentages_at_99_or_101():
    for counts in ([1, 1, 1], [1, 1, 1, 1], [1, 2, 2, 2], [25, 6, 4, 3], [1, 0, 0]):
        percentages = reporting._percentages(counts)
        assert abs(sum(percentages) - 100.0) <= 0.1, counts


def test_an_unknown_ticket_type_stays_visible_as_other():
    people = [
        {
            "name": {"full": "Known"},
            "roles": ["volunteer"],
            "attributes": {"ticket_type": "Designer"},
        },
        {
            "name": {"full": "Unknown"},
            "roles": ["volunteer"],
            "attributes": {"ticket_type": "Student"},
        },
    ]
    mix = reporting.types(people)
    labels = [row["label"] for row in mix["rows"]]
    assert labels[-1] == reporting.OTHER_LABEL
    assert mix["rows"][-1]["count"] == 1
    assert abs(sum(row["percent"] for row in mix["rows"]) - 100.0) <= 0.1


def test_the_funnel_marks_the_untracked_click_as_untracked():
    rows = [
        {"channel": "email", "status": "sent", "at": datetime(2026, 7, 1, 9, 0)}
        for _ in range(4)
    ]
    people = [
        {"roles": ["volunteer"], "attributes": {"ticket_type": "Designer"}}
    ]
    funnel = reporting.funnel(rows, people)
    assert funnel["sent"] == 4
    assert funnel["signed_up"] == 1
    assert funnel["clicked"] is None
    assert funnel["click_tracked"] is False
    assert funnel["signed_up_percent"] == 25.0


def test_signup_series_counts_dated_signups_only():
    people = [
        {
            "roles": ["volunteer"],
            "attributes": {"ticket_type": "Designer", "signup_at": "2026-07-01"},
        },
        {
            "roles": ["volunteer"],
            "attributes": {"ticket_type": "Designer", "signup_at": "2026-07-01"},
        },
        {
            "roles": ["volunteer"],
            "attributes": {"ticket_type": "Designer", "signup_at": "2026-07-03"},
        },
        {"roles": ["volunteer"], "attributes": {"ticket_type": "Designer"}},
    ]
    summary = reporting.signup_summary(people)
    assert summary["total"] == 4
    assert summary["undated"] == 1
    assert [item["count"] for item in summary["series"]] == [2, 0, 1]
    assert summary["best_day"] == 2
    assert summary["days_with_signups"] == 2


# ---------------------------------------------------------------------------
# Aggregations: SVG geometry
# ---------------------------------------------------------------------------


def test_sparkline_returns_path_data_for_flat_and_single_series():
    assert reporting.sparkline([], 100, 40) == ""
    flat = reporting.sparkline([0, 0, 0], 100, 40)
    assert flat.startswith("M") and flat.count("L") == 2
    assert "40.0" in flat  # a flat zero line sits on the baseline
    single = reporting.sparkline([5], 100, 40)
    assert single == "M0.0,0.0"


def test_the_line_chart_stays_inside_its_box():
    values = [0, 3, 9, 12]
    chart = reporting.line_chart(values, width=400, height=120, left=30)
    assert chart["max"] == 12
    for x, y in [tuple(map(float, point.split(","))) for point in chart["points"].split()]:
        assert 30 <= x <= 400
        assert 0 <= y <= 120
    assert chart["axis_labels"] == []
    assert len(chart["ticks"]) >= 2
    assert chart["last"]["y"] < 120


def test_the_bar_chart_draws_one_bar_per_day():
    values = [0, 2, 5, 1, 0]
    chart = reporting.bar_chart(values, width=500, height=100)
    assert len(chart["bars"]) == 5
    assert chart["bars"][0]["height"] == 0.0
    assert chart["bars"][2]["height"] > chart["bars"][1]["height"]
    for bar in chart["bars"]:
        assert bar["x"] >= chart["left"]
        assert bar["x"] + bar["width"] <= chart["width"]


# ---------------------------------------------------------------------------
# The screen
# ---------------------------------------------------------------------------


def test_four_tabs_switch_with_css_only_and_use_the_house_idiom(client):
    body = client.get(REPORT_PATH).text
    assert body.count('<input type="radio" name="vt"') == 4
    assert body.count("<label for=\"vt") == 4
    assert '<div class="vtabs">' in body
    assert '<nav class="tabs">' in body
    for label in ("Overview", "Email", "Signups", "Volunteer types"):
        assert label in body
    # CSS-only: the tabs are radios and labels, and the page itself adds no
    # inline script. PRD 54 puts the one shared console.js tag on every screen
    # (for the Ask button); nothing on the report calls into it.
    assert body.lower().count("<script") == 1
    assert '<script src="/static/console.js" defer></script>' in body
    assert '<a class="nav-item active" href="/volunteers/report">' in body
    assert client.post(REPORT_PATH).status_code == 405  # GET renders; POST does not


def test_the_report_counts_equal_the_fixture_rows(client):
    """§7.2: assert totals, not formatting."""
    data = demo()
    expected = direct_counts(data)
    body = client.get(REPORT_PATH).text

    assert one_stat(body, "Signed up") in numbers_with_thousands(expected["signups"])
    assert one_stat(body, "Emails sent") in numbers_with_thousands(expected["sent"])
    assert one_stat(body, "Channels") in numbers_with_thousands(expected["channels"])
    assert one_stat(body, "Replies") in numbers_with_thousands(expected["replied"])
    assert one_stat(body, "Bounced") in numbers_with_thousands(expected["bounced"])
    assert one_stat(body, "Suppressed") in numbers_with_thousands(
        expected["suppressed"]
    )
    assert one_stat(body, "Total volunteers") in numbers_with_thousands(
        expected["signups"]
    )

    summary = reporting.overview(email_rows(demo()["outreach"]))
    assert summary["sent"] == expected["sent"]
    assert summary["delivered"] == expected["delivered"]
    assert summary["replied"] == expected["replied"]
    assert summary["bounced"] == expected["bounced"]
    assert summary["failed"] == expected["failed"]
    assert summary["queued"] == expected["queued"]


def test_the_signup_target_comes_from_facts_yaml(facts_file, monkeypatch):
    payload = facts_file.read_text(encoding="utf-8").replace(
        "  format: in-person", "  format: in-person\n  volunteer_target: 251"
    )
    facts_file.write_text(payload, encoding="utf-8")
    facts_lib.clear_cache()
    with build_client(monkeypatch) as client:
        body = client.get(REPORT_PATH).text
    assert "of a 251 target" in body
    assert "15.1%" in body  # 38 of 251
    assert "213 still to go" in body
    assert "target not set" not in body


def test_a_null_target_reads_target_not_set_and_computes_no_percentage(client):
    body = client.get(REPORT_PATH).text
    assert "Target not set." in body
    assert "no target to reach" in body
    assert "no denominator" in body
    # The signup figure is still shown, on its own.
    assert one_stat(body, "Signed up") in numbers_with_thousands(38)
    # No percentage of a target that does not exist.
    assert "of a" not in body.split('class="k">Signed up</div>', 1)[1].split("</a>", 1)[0]
    assert "still to go" not in body
    assert "days — the rate has to change" not in body


def test_the_types_tab_shows_counts_and_percentages_summing_to_100(client):
    data = demo()
    expected = Counter(
        (person.get("attributes") or {}).get("ticket_type")
        for person in data["people"]
        if "volunteer" in person["roles"]
    )
    body = client.get(REPORT_PATH + "?tab=4").text
    names = re.findall(r'<div class="tn">.*?>([^<]+)</a> <span[^>]*>([\d.]+)%</span>', body)
    counts = re.findall(r'<div class="tv">(\d+)</div>', body)
    assert [name for name, _ in names] == [
        "Technical Volunteer",
        "Project Manager",
        "Non-technical Volunteer",
        "Designer",
    ]
    assert [int(value) for value in counts] == [25, 6, 4, 3]
    assert [int(value) for value in counts] == [
        expected["Technical Volunteer"],
        expected["Project Manager"],
        expected["Non-technical Volunteer"],
        expected["Designer"],
    ]
    percentages = [float(value) for _, value in names]
    assert abs(sum(percentages) - 100.0) <= 0.1


def test_the_daily_chart_is_inline_svg_and_the_page_makes_no_external_request(client):
    body = client.get(REPORT_PATH).text
    assert "<svg" in body
    assert body.count("<svg") >= 2  # sends per day and cumulative signups
    # One same-origin script for the assistant (PRD 54); no inline script and
    # no external request anywhere on the page.
    assert body.lower().count("<script") == 1
    assert '<script src="/static/console.js" defer></script>' in body
    assert "http://" not in body
    assert "https://" not in body
    assert "<link rel=\"stylesheet\" href=\"/static/console.css\">" in body


def test_every_headline_number_opens_the_rows_behind_it(client):
    data = demo()
    expected = direct_counts(data)
    body = client.get(REPORT_PATH).text
    links = set(re.findall(r'href="([^"]+)"', body))
    links = {html.unescape(link) for link in links}

    assert "/volunteers?stage=volunteer&ticket=any" in links
    assert "?tab=2&rows=sent" in links
    assert "?tab=1&rows=channels" in links
    assert "?tab=2&rows=replied" in links
    assert "?tab=2&rows=bounced" in links

    sent_page = client.get(REPORT_PATH + "?tab=2&rows=sent").text
    assert f'{expected["sent"]} rows' in rows_card(sent_page)
    assert '<input type="radio" name="vt" id="vt2" checked>' in sent_page

    channels_page = client.get(REPORT_PATH + "?tab=1&rows=channels")
    assert f'{expected["channels"]} rows' in rows_card(channels_page.text)

    signups_page = client.get(REPORT_PATH + "?tab=3&rows=signups")
    assert f'{expected["signups"]} rows' in rows_card(signups_page.text)

    # A ticket type links to the roster filtered to exactly those people.
    roster = client.get("/volunteers?stage=volunteer&ticket=Technical%20Volunteer")
    assert roster.status_code == 200
    assert "25 people" in roster.text

    # A junk page number is clamped, not a 500.
    assert client.get(f"{REPORT_PATH}?tab=2&rows=sent&page=abc").status_code == 200


def test_the_csv_is_the_same_numbers_as_the_page(client):
    response = client.get(REPORT_PATH + ".csv")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    lines = response.text.strip().splitlines()
    assert lines[0] == "section,metric,value,note"
    assert len(lines) > 20
    assert "<html" not in response.text.lower()
    expected = direct_counts(demo())
    assert f"overview,signed_up,{expected['signups']}," in response.text
    assert f"overview,emails_sent,{expected['sent']}," in response.text
    assert "overview,opened,not tracked," in response.text
    assert "signups,click_tracked,no," in response.text

    # Every metric the page headlines also appears in the CSV.
    body = client.get(REPORT_PATH).text
    assert f"overview,channels,{expected['channels']}," in response.text
    assert one_stat(body, "Channels") in numbers_with_thousands(expected["channels"])


def test_every_tab_renders_its_empty_state_on_an_empty_database(empty_client):
    for tab, message in (
        ("1", "No data yet — no dated email sends."),
        ("2", "No data yet — no email sends recorded."),
        ("3", "No data yet — no dated signups."),
        ("4", "No data yet — no ticket types."),
    ):
        response = empty_client.get(f"{REPORT_PATH}?tab={tab}")
        assert response.status_code == 200
        body = response.text
        assert message in body, tab
        assert "<svg" not in body  # no chart is drawn from no data
        cleaned = re.sub(r"var\(--[a-z0-9-]+\)", "", body)
        assert "--" not in cleaned
        assert not re.search(r"\b(nan|inf|infinity)\b", body, re.I)
        assert "None" not in body


def test_zero_sends_with_signups_renders_the_signups_without_crashing(facts_file, monkeypatch):
    """Zero outreach rows does not hide people: two tabs have data, two are empty."""
    data = demo()
    data["outreach"] = []
    data["channels"] = []
    data["suppressions"] = []
    with build_client(monkeypatch, store=FakeReportStore(data)) as client:
        for tab in ("1", "2", "3", "4"):
            assert client.get(f"{REPORT_PATH}?tab={tab}").status_code == 200
        overview = client.get(f"{REPORT_PATH}?tab=1").text
        signups = client.get(f"{REPORT_PATH}?tab=3").text
        types_page = client.get(f"{REPORT_PATH}?tab=4").text
    assert "No data yet — no dated email sends." in overview
    assert one_stat(signups, "Signed up") == "38"
    assert one_stat(types_page, "Technical") == "25"
    assert not re.search(r"\b(nan|inf|infinity)\b", overview + signups + types_page, re.I)


def test_the_empty_database_csv_is_honest(empty_client):
    response = empty_client.get(REPORT_PATH + ".csv")
    assert response.status_code == 200
    assert "overview,signed_up,0," in response.text
    assert "overview,emails_sent,0," in response.text
    assert "overview,volunteer_target,not set," in response.text
    assert "nan" not in response.text.lower()
    assert "inf" not in response.text.lower()


def test_a_target_fills_the_facts_form_and_the_report(facts_file, monkeypatch):
    """The target is a fact: the screen that owns it can set it."""
    payload = facts_file.read_text(encoding="utf-8").replace(
        "  format: in-person", "  format: in-person\n  volunteer_target: 251"
    )
    facts_file.write_text(payload, encoding="utf-8")
    facts_lib.clear_cache()
    with build_client(monkeypatch) as client:
        form = client.get("/settings/facts").text
        assert 'name="volunteer_target"' in form
        assert "Volunteer report (PRD 49)" in form
        assert 'value="251"' in form


def test_the_report_renders_through_the_console_shell(client):
    body = client.get(REPORT_PATH).text
    for marker in (
        'class="ribbon"',
        'class="sidebar"',
        'class="topbar"',
        'class="page"',
        '<h1>Volunteer report</h1>',
        "GiveCamp Console",
    ):
        assert marker in body
    assert "<title>Volunteer report · GiveCamp Console</title>" in body
    assert templates.env.get_template("volunteers/report.html") is not None


def test_the_report_reads_nothing_it_cannot_say_out_loud(client):
    """The screen names the two things it cannot know instead of guessing."""
    body = client.get(REPORT_PATH).text
    assert "no tracking pixel" in body
    assert "not tracked" in body
    assert "identity, not proof" in body
    # No sample data from the mockup leaks in as if it were real.
    for sample in ("3,899", "Aisha", "sample data", "Design sample"):
        assert sample not in body
