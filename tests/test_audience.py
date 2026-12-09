"""PRD 44 · campaign audience: lists, membership and the skip breakdown.

Three layers, all offline:

* ``sgc.audience`` is exercised as pure functions over hand-built dicts;
* the five routes run against ``AudienceFakeStore`` in this file, which keeps
  roster rows, suppressions and sends in memory;
* the repository writes run against in-memory collections patched in place, so
  the delete/keep-the-list binding and the "remove leaves the roster" promise are
  asserted through the real repo functions, not the fake.

No test here opens MongoDB, the network, or the production cluster.
"""

from __future__ import annotations

import random
import re
from copy import deepcopy
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any, Optional

import pytest
from bson import ObjectId
from fastapi.testclient import TestClient

from app.campaign_stores import AudienceError, CampaignStore, get_campaign_store
from app.main import create_app
from app.rosters import parse_csv
from sgc.audience import (
    SKIP_REASONS,
    audience_summary,
    resolve_members,
    skip_breakdown,
)
from sgc.normalize import normalize_email
from sgc.repo import campaigns as campaigns_repo
from sgc.repo import organizations as orgs_repo
from sgc.repo import outreach as outreach_repo
from sgc.repo import people as people_repo
from sgc.repo import runs as runs_repo
from sgc.repo import settings as settings_repo
from sgc.repo import suppressions as suppressions_repo
from tests.conftest import FakeCampaignStore

NOW = datetime(2026, 9, 2, 18, 0, tzinfo=timezone.utc)

# ---------------------------------------------------------------------------
# Pure-function fixtures
# ---------------------------------------------------------------------------


def person(
    pid: str,
    name: str,
    email: Optional[str] = None,
    first_year: Any = None,
) -> dict[str, Any]:
    document: dict[str, Any] = {
        "_id": pid,
        "name": {"full": name},
        "roles": ["volunteer"],
    }
    if email is not None:
        document["emails"] = [
            {
                "address": email,
                "address_normalized": normalize_email(email),
                "status": "unverified",
            }
        ]
    if first_year is not None:
        document["attributes"] = {"first_year": first_year}
    return document


def org(oid: str, name: str, email: Optional[str] = None, city: str = "") -> dict[str, Any]:
    document: dict[str, Any] = {"_id": oid, "name": name, "kind": "nonprofit"}
    if email is not None:
        document["emails"] = [
            {
                "address": email,
                "address_normalized": normalize_email(email),
                "status": "unverified",
            }
        ]
    if city:
        document["address"] = {"city": city}
    return document


def campaign_of(*members: dict[str, str], slug: str = "volunteers-2026") -> dict[str, Any]:
    return {
        "slug": slug,
        "name": "2026 volunteers",
        "year": 2026,
        "list_id": "list-volunteers-2026",
        "list_name": "2026 volunteers",
        "members": list(members),
    }


def suppression(email: str, reason: str, *, active: bool = True) -> dict[str, Any]:
    return {
        "email_normalized": normalize_email(email),
        "reason": reason,
        "active": active,
    }


def other_send(
    email: str,
    *,
    campaign_slug: str = "alumni-2026",
    campaign_name: str = "2026 alumni",
    at: Any = NOW,
) -> dict[str, Any]:
    return {
        "event_key": f"legacy|{campaign_slug}|email|{normalize_email(email)}",
        "campaign_slug": campaign_slug,
        "campaign_name": campaign_name,
        "channel": "email",
        "status": "sent",
        "at": at,
        "recipient": {"email_normalized": normalize_email(email)},
    }


def summary(
    campaign: dict[str, Any],
    people: list[dict[str, Any]],
    organizations: Optional[list[dict[str, Any]]] = None,
    suppressions: Optional[list[dict[str, Any]]] = None,
    outreach_rows: Optional[list[dict[str, Any]]] = None,
) -> dict[str, Any]:
    return audience_summary(
        campaign,
        people=people,
        organizations=organizations or [],
        suppressions=suppressions or [],
        outreach_rows=outreach_rows or [],
    )


# ---------------------------------------------------------------------------
# 7.1 / 7.6 · resolution: one table row, three columns, one skip reason
# ---------------------------------------------------------------------------


def test_resolve_members_reads_name_email_and_the_domain_column():
    people = [
        person("p1", "Aisha Okafor", "aisha.o@example.org", 2024),
        person("p2", "No Email Person"),
    ]
    organizations = [org("o1", "Seattle Food Bank", "info@example.org", "Seattle")]
    campaign = campaign_of(
        {"kind": "person", "id": "p1"},
        {"kind": "person", "id": "p2"},
        {"kind": "org", "id": "o1"},
    )
    rows = resolve_members(campaign, people, organizations)
    assert [row["name"] for row in rows] == [
        "Aisha Okafor",
        "No Email Person",
        "Seattle Food Bank",
    ]
    assert rows[0]["email"] == "aisha.o@example.org"
    assert rows[0]["domain_label"] == "First year"
    assert rows[0]["domain_value"] == "2024"
    assert rows[2]["domain_label"] == "City"
    assert rows[2]["domain_value"] == "Seattle"
    assert rows[1]["email_normalized"] == ""
    assert all(row["resolved"] for row in rows)


def test_unresolved_member_is_kept_and_skipped_as_no_email():
    campaign = campaign_of({"kind": "person", "id": "deleted-person"})
    breakdown = skip_breakdown(campaign)
    assert breakdown["audience"] == 1
    assert breakdown["skipped"]["no_email"] == 1
    assert breakdown["will_send"] == 0
    assert breakdown["rows"][0]["resolved"] is False


# ---------------------------------------------------------------------------
# 7.2 / 7.6 / 7.7 · each reason in isolation and the precedence rule
# ---------------------------------------------------------------------------


def test_bounced_suppression_in_isolation():
    people = [person("p1", "Bounced Person", "bounce@example.org")]
    campaign = campaign_of({"kind": "person", "id": "p1"})
    breakdown = summary(
        campaign,
        people,
        suppressions=[suppression("bounce@example.org", "hard_bounce")],
    )
    assert breakdown["skipped"]["bounced"] == 1
    assert sum(breakdown["skipped"].values()) == 1
    assert breakdown["will_send"] == 0
    assert breakdown["reasons"][0]["label"] == "Bounced back"


def test_duplicate_normalisation_is_case_insensitive():
    people = [
        person("p1", "First", "A@b.com"),
        person("p2", "Second", "a@B.COM"),
    ]
    campaign = campaign_of(
        {"kind": "person", "id": "p1"}, {"kind": "person", "id": "p2"}
    )
    breakdown = summary(campaign, people)
    assert breakdown["audience"] == 2
    assert breakdown["skipped"]["duplicates"] == 1
    assert breakdown["will_send"] == 1
    assert breakdown["rows"][0]["email_normalized"] == "a@b.com"
    assert breakdown["rows"][1]["email_normalized"] == "a@b.com"


def test_unsubscribed_beats_duplicate_and_is_counted_in_one_bucket():
    """PRD §7.7: highest precedence wins, never two buckets for one address."""
    people = [
        person("p1", "First", "same@example.org"),
        person("p2", "Second", "same@example.org"),
    ]
    campaign = campaign_of(
        {"kind": "person", "id": "p1"}, {"kind": "person", "id": "p2"}
    )
    breakdown = summary(
        campaign,
        people,
        suppressions=[suppression("same@example.org", "unsubscribe")],
    )
    assert breakdown["skipped"]["unsubscribed"] == 2
    assert breakdown["skipped"]["duplicates"] == 0
    assert breakdown["will_send"] == 0
    assert {row["skip"] for row in breakdown["rows"]} == {"unsubscribed"}


def test_no_email_address_is_never_in_the_send_count():
    people = [person("p1", "Name Only")]
    campaign = campaign_of({"kind": "person", "id": "p1"})
    breakdown = summary(campaign, people)
    assert breakdown["skipped"]["no_email"] == 1
    assert breakdown["will_send"] == 0


def test_another_campaign_already_emailed_them_names_campaign_and_date():
    people = [person("p1", "Dana Whitfield", "dana@example.org")]
    campaign = campaign_of({"kind": "person", "id": "p1"})
    breakdown = summary(
        campaign, people, outreach_rows=[other_send("dana@example.org")]
    )
    assert breakdown["skipped"]["contacted"] == 1
    assert breakdown["will_send"] == 0
    contacted = breakdown["reasons"][2]
    assert contacted["key"] == "contacted"
    assert "2026 alumni" in contacted["hint"]
    assert "2 Sep" in contacted["hint"]
    assert breakdown["contacted_detail"][0]["campaign"] == "2026 alumni"


def test_this_campaigns_own_sends_are_not_already_contacted():
    people = [person("p1", "Dana Whitfield", "dana@example.org")]
    campaign = campaign_of({"kind": "person", "id": "p1"})
    own = other_send(
        "dana@example.org",
        campaign_slug="volunteers-2026",
        campaign_name="2026 volunteers",
    )
    breakdown = summary(campaign, people, outreach_rows=[own])
    assert breakdown["skipped"]["contacted"] == 0
    assert breakdown["will_send"] == 1


def test_inactive_suppression_is_ignored():
    people = [person("p1", "Person", "p@example.org")]
    campaign = campaign_of({"kind": "person", "id": "p1"})
    breakdown = summary(
        campaign,
        people,
        suppressions=[suppression("p@example.org", "unsubscribe", active=False)],
    )
    assert breakdown["skipped"]["unsubscribed"] == 0
    assert breakdown["will_send"] == 1


# ---------------------------------------------------------------------------
# 7.3 / 7.4 · card order and the arithmetic identity
# ---------------------------------------------------------------------------


def test_skip_card_order_and_labels_are_exactly_the_prd_order():
    people = [
        person("p1", "A", "a@example.org"),
        person("p2", "B", "b@example.org"),
        person("p3", "C"),
    ]
    campaign = campaign_of(
        {"kind": "person", "id": "p1"},
        {"kind": "person", "id": "p2"},
        {"kind": "person", "id": "p3"},
    )
    breakdown = summary(
        campaign,
        people,
        suppressions=[suppression("a@example.org", "spam_complaint")],
        outreach_rows=[other_send("b@example.org")],
    )
    assert [reason["label"] for reason in breakdown["reasons"]] == [
        "Bounced back",
        "Duplicates",
        "Already contacted",
        "Unsubscribed",
        "No email address",
    ]
    assert [reason["count"] for reason in breakdown["reasons"]] == [1, 0, 1, 0, 1]
    assert breakdown["audience"] == 3
    assert breakdown["will_send"] == 0


@pytest.mark.parametrize("seed", range(20))
def test_arithmetic_identity_holds_over_generated_audiences(seed):
    rng = random.Random(seed)
    size = rng.randint(0, 14)
    emails = ["a@example.org", "b@example.org", "C@example.org", "", "d@example.org"]
    people: list[dict[str, Any]] = []
    members: list[dict[str, str]] = []
    for index in range(size):
        email = rng.choice(emails)
        pid = f"p{index}"
        people.append(person(pid, f"Person {index}", email or None))
        members.append({"kind": "person", "id": pid})

    suppressions = [
        suppression(email, reason)
        for email in {normalize_email(value) for value in emails if value}
        if rng.random() < 0.4
        for reason in [rng.choice(["hard_bounce", "unsubscribe", "spam_complaint"])]
    ]
    outreach_rows = [
        other_send(email)
        for email in {normalize_email(value) for value in emails if value}
        if rng.random() < 0.35
    ]
    campaign = campaign_of(*members)
    breakdown = summary(
        campaign,
        people,
        suppressions=suppressions,
        outreach_rows=outreach_rows,
    )

    skipped_total = sum(breakdown["skipped"].values())
    assert breakdown["audience"] - skipped_total == breakdown["will_send"]
    assert breakdown["will_send"] == sum(
        1 for row in breakdown["rows"] if row["skip"] is None
    )
    assert all(count >= 0 for count in breakdown["skipped"].values())
    assert set(breakdown["skipped"]) == {key for key, _, _ in SKIP_REASONS}


# ---------------------------------------------------------------------------
# Route fake: roster rows, sends and list records in memory
# ---------------------------------------------------------------------------


def _full_name(document: dict[str, Any]) -> str:
    name = document.get("name") or {}
    return str(name.get("full") or "") if isinstance(name, dict) else str(name)


def _email(document: dict[str, Any]) -> str:
    for item in document.get("emails") or []:
        address = normalize_email(item.get("address"))
        if address:
            return address
    return ""


class AudienceFakeStore(FakeCampaignStore):
    """The real route surface over in-memory roster and ledger rows."""

    def __init__(
        self,
        *,
        people: Optional[list[dict[str, Any]]] = None,
        organizations: Optional[list[dict[str, Any]]] = None,
        members: Optional[list[dict[str, str]]] = None,
        outreach_rows: Optional[list[dict[str, Any]]] = None,
        suppressions: Optional[list[dict[str, Any]]] = None,
        slug: str = "volunteers-2026",
        name: str = "2026 volunteers",
    ) -> None:
        row = {
            "slug": slug,
            "name": name,
            "kind": "volunteer_recruitment",
            "status": "draft",
            "year": 2026,
            "list_id": f"list-{slug}",
            "list_name": name,
            "template_id": "tpl-volunteer-info",
            "template_name": "Volunteer info & schedule",
            "people": len(members or []),
            "members": [dict(item) for item in members or []],
        }
        super().__init__(rows=[row], sends={slug: []})
        self.people = {
            str(doc["_id"]): deepcopy(doc) for doc in people or []
        }
        self.organizations = {
            str(doc["_id"]): deepcopy(doc) for doc in organizations or []
        }
        self.outreach_rows = list(outreach_rows or [])
        self.suppressions = list(suppressions or [])
        self.list_record: Optional[dict[str, Any]] = None
        self.writes: list[str] = []

    # -- lookups ----------------------------------------------------------
    def _person_match(self, name: str = "", email: str = "") -> Optional[dict[str, Any]]:
        normalized = normalize_email(email)
        if name and normalized:
            for document in self.people.values():
                if _full_name(document) == name and _email(document) == normalized:
                    return document
        if normalized:
            for document in self.people.values():
                if _email(document) == normalized:
                    return document
        if name:
            for document in self.people.values():
                if _full_name(document) == name:
                    return document
        return None

    def _org_match(self, name: str = "", email: str = "") -> Optional[dict[str, Any]]:
        normalized = normalize_email(email)
        if normalized:
            for document in self.organizations.values():
                if _email(document) == normalized:
                    return document
        if name:
            for document in self.organizations.values():
                if str(document.get("name") or "") == name:
                    return document
        return None

    def _touch(self) -> None:
        row = self.rows[0]
        row["people"] = len(row.get("members") or [])

    def _save_list(self, source: str) -> None:
        row = self.rows[0]
        self.list_record = {
            "id": row["list_id"],
            "name": row["list_name"],
            "source": (self.list_record or {}).get("source") or source,
            "members": [dict(item) for item in row.get("members") or []],
        }

    # -- read model -------------------------------------------------------
    def audience(self, slug: str) -> dict[str, Any]:
        row = self._row(slug)
        breakdown = audience_summary(
            row,
            people=list(self.people.values()),
            organizations=list(self.organizations.values()),
            suppressions=self.suppressions,
            outreach_rows=self.outreach_rows,
        )
        kinds = {str(item.get("kind")) for item in breakdown["rows"]}
        if kinds == {"person"}:
            domain_header = "First year"
        elif kinds == {"org"}:
            domain_header = "City"
        elif kinds:
            domain_header = "First year / City"
        else:
            domain_header = "First year"
        return {
            "campaign": {"slug": slug, "name": row["name"], "year": row["year"]},
            "list": {
                "id": row["list_id"],
                "name": row["list_name"],
                "saved": self.list_record is not None,
                "source": (self.list_record or {}).get("source", ""),
                "built_at": "2 Sep" if self.list_record else "",
                "used_by": 1 if self.list_record else 0,
                "count": breakdown["audience"],
            },
            "audience": breakdown["audience"],
            "skipped": breakdown["skipped"],
            "will_send": breakdown["will_send"],
            "reasons": breakdown["reasons"],
            "rows": breakdown["rows"],
            "contacted_detail": breakdown["contacted_detail"],
            "contacted_hint": breakdown["contacted_hint"],
            "domain_header": domain_header,
            "empty": breakdown["audience"] == 0,
            "show_import": False,
            "preview": None,
            "import_counts": None,
        }

    # -- verbs ------------------------------------------------------------
    def audience_add(
        self,
        slug: str,
        *,
        kind: str = "person",
        member_id: str = "",
        name: str = "",
        email: str = "",
        org_kind: str = "",
    ) -> dict[str, Any]:
        row = self._row(slug)
        if kind.startswith("org"):
            clean_kind = "org"
            document = self._org_match(name, email)
        else:
            clean_kind = "person"
            document = self._person_match(name, email)
        if document is None:
            raise AudienceError(
                "invalid_member", f"No roster row matches {name or email!r}."
            )
        identifier = str(document["_id"])
        if any(
            str(item.get("kind")) == clean_kind
            and str(item.get("id")) == identifier
            for item in row.get("members") or []
        ):
            raise AudienceError(
                "already_member", "That roster row is already on this list."
            )
        row["members"].append({"kind": clean_kind, "id": document["_id"]})
        self._touch()
        self._save_list("manual")
        self.writes.append("audience add")
        return self.audience(slug)

    def audience_remove(self, slug: str, ids: list[str]) -> dict[str, Any]:
        row = self._row(slug)
        wanted = {str(value) for value in ids if value}
        if not wanted:
            raise AudienceError("empty_selection", "Choose at least one row.")
        kept = [
            item
            for item in row["members"]
            if f"{item['kind']}:{item['id']}" not in wanted
            and str(item["id"]) not in wanted
        ]
        if len(kept) == len(row["members"]):
            raise AudienceError("not_found", "None of those rows are on this list.")
        row["members"] = kept
        self._touch()
        self._save_list("manual")
        self.writes.append("audience remove")
        return self.audience(slug)

    def audience_update_field(
        self, slug: str, member_id: str, field_name: str, raw_value: Any
    ) -> dict[str, Any]:
        row = self._row(slug)
        member = next(
            (item for item in row["members"] if str(item["id"]) == str(member_id)),
            None,
        )
        if member is None:
            raise AudienceError("not_found", "Not a member of this list.")
        if field_name not in ("name", "email"):
            raise AudienceError("invalid_value", "Not an editable field.")
        value = str(raw_value or "").strip()
        if field_name == "name" and not value:
            raise AudienceError("invalid_value", "Name cannot be empty")
        if field_name == "email" and value and not normalize_email(value):
            raise AudienceError("invalid_value", f"{value!r} is not a valid email")
        document = (
            self.people.get(str(member_id))
            if member["kind"] == "person"
            else self.organizations.get(str(member_id))
        )
        if document is None:
            raise AudienceError("not_found", "That roster row no longer exists.")
        if field_name == "name":
            document["name"] = {"full": value}
        else:
            document["emails"] = [
                {
                    "address": value,
                    "address_normalized": normalize_email(value),
                    "status": "unverified",
                }
            ]
        self.writes.append("audience field")
        return {
            "kind": member["kind"],
            "id": str(member_id),
            "name": _full_name(document) if member["kind"] == "person" else document["name"],
            "email": value,
        }

    def _import_scan(self, text: str) -> dict[str, Any]:
        headers, body = parse_csv(text)
        name_index = next(
            (i for i, header in enumerate(headers) if header.lower() == "name"), 0
        )
        email_index = next(
            (i for i, header in enumerate(headers) if header.lower() == "email"), 1
        )
        existing = {
            (str(item["kind"]), str(item["id"]))
            for item in self.rows[0].get("members") or []
        }
        rows: list[dict[str, Any]] = []
        new_refs: list[dict[str, Any]] = []
        counts = {"new": 0, "already": 0, "unknown": 0, "duplicate": 0, "error": 0}
        for offset, values in enumerate(body):
            name = values[name_index] if name_index < len(values) else ""
            email = values[email_index] if email_index < len(values) else ""
            document = self._person_match(name, email)
            result = {
                "row": offset + 2,
                "name": name,
                "email": email,
                "result": "",
                "message": "",
            }
            if document is None:
                counts["unknown"] += 1
                result.update(result="unknown", message="not on the roster")
            else:
                key = ("person", str(document["_id"]))
                if key in existing:
                    counts["already"] += 1
                    result.update(result="already", message="already on this list")
                else:
                    existing.add(key)
                    counts["new"] += 1
                    new_refs.append({"kind": "person", "id": document["_id"]})
                    result.update(result="new", message="will be added")
            rows.append(result)
        return {
            "rows": rows,
            "counts": counts,
            "new_refs": new_refs,
            "new_count": counts["new"],
            "raw": text,
        }

    def audience_import_preview(self, slug: str, text: str) -> dict[str, Any]:
        self._row(slug)
        view = self.audience(slug)
        view["show_import"] = True
        view["preview"] = self._import_scan(text)
        return view

    def audience_import_apply(self, slug: str, text: str) -> dict[str, Any]:
        row = self._row(slug)
        scan = self._import_scan(text)
        row["members"].extend(scan["new_refs"])
        self._touch()
        if scan["new_refs"]:
            self._save_list("import")
            self.writes.append("audience import")
        view = self.audience(slug)
        view["import_counts"] = dict(scan["counts"])
        return view


PEOPLE = [
    person("p1", "Aisha Okafor", "aisha.o@example.org", 2024),
    person("p2", "Kevin Zhao", "kevin.z@example.org", 2025),
    person("p3", "No Email Person"),
    person("p4", "Dana Whitfield", "dana.w@example.org", 2026),
    # Two roster rows intentionally share one address: the duplicate case.
    person("p5", "Aisha Duplicate", "aisha.o@example.org", 2023),
]
ORGS = [org("o1", "Seattle Food Bank", "info@seattlefoodbank.example", "Seattle")]


def make_store(
    members: Optional[list[dict[str, str]]] = None,
    *,
    outreach_rows: Optional[list[dict[str, Any]]] = None,
    suppressions: Optional[list[dict[str, Any]]] = None,
) -> AudienceFakeStore:
    return AudienceFakeStore(
        people=PEOPLE,
        organizations=ORGS,
        members=members or [],
        outreach_rows=outreach_rows or [],
        suppressions=suppressions or [],
    )


@pytest.fixture()
def audience_store() -> AudienceFakeStore:
    return make_store()


def make_client(store: AudienceFakeStore) -> TestClient:
    application = create_app()
    application.dependency_overrides[get_campaign_store] = lambda: store
    return TestClient(application)


@pytest.fixture()
def client(monkeypatch, audience_store):
    monkeypatch.setenv("SGC_ENV", "test")
    with make_client(audience_store) as test_client:
        yield test_client


def skip_count(body: str, label: str) -> int:
    match = re.search(
        r"<b>" + re.escape(label) + r"</b>.*?<b class=\"n[^\"]*\">(\d+)</b>",
        body,
        re.S,
    )
    assert match is not None, f"{label!r} was not in the skip card"
    return int(match.group(1))


def will_send(body: str) -> int:
    match = re.search(
        r"<b>Will actually send</b>.*?<b class=\"n[^\"]*\">(\d+)</b>", body, re.S
    )
    assert match is not None, "the total row was not in the skip card"
    return int(match.group(1))


# ---------------------------------------------------------------------------
# 7.1 · Tab 1 shows the editable table
# ---------------------------------------------------------------------------


def test_tab_one_renders_the_member_table_with_editable_name_and_email(monkeypatch):
    monkeypatch.setenv("SGC_ENV", "test")
    store = make_store(
        [
            {"kind": "person", "id": "p1"},
            {"kind": "person", "id": "p2"},
            {"kind": "org", "id": "o1"},
        ]
    )
    with make_client(store) as client:
        body = client.get("/volunteers/campaigns/volunteers-2026").text
    assert "Aisha Okafor" in body
    assert "aisha.o@example.org" in body
    assert "Seattle Food Bank" in body
    assert "First year / City" in body
    assert body.count('data-cell="name"') == 3
    assert body.count('data-cell="email"') == 3
    assert body.count('class="rowx"') == 3
    assert 'form="audience-add"' in body
    assert "adds an existing roster row" in body
    assert "Who gets skipped" in body
    # One self-hosted defer script; no inline script, no CDN (BRIEF rule).
    assert body.count("<script") == 1
    assert 'src="/static/console.js" defer' in body


def test_domain_column_header_depends_on_the_member_kinds(monkeypatch):
    monkeypatch.setenv("SGC_ENV", "test")
    with make_client(make_store([{"kind": "person", "id": "p1"}])) as client:
        people_only = client.get("/volunteers/campaigns/volunteers-2026").text
    with make_client(make_store([{"kind": "org", "id": "o1"}])) as org_client:
        orgs_only = org_client.get("/volunteers/campaigns/volunteers-2026").text
    assert "First year" in people_only
    assert "2024" in people_only
    assert "City" in orgs_only
    assert "Seattle" in orgs_only


# ---------------------------------------------------------------------------
# 7.2 · add, duplicate email and the "already on the list" refusal
# ---------------------------------------------------------------------------


def test_add_succeeds_then_the_same_email_is_a_duplicate_not_a_send(monkeypatch):
    monkeypatch.setenv("SGC_ENV", "test")
    store = make_store()
    with make_client(store) as client:
        first = client.post(
            "/campaigns/volunteers-2026/audience/add",
            data={"kind": "person", "name": "Aisha Okafor", "email": "aisha.o@example.org"},
            follow_redirects=False,
        )
        assert first.status_code == 303
        body = client.get("/volunteers/campaigns/volunteers-2026").text
        assert "Aisha Okafor" in body
        assert skip_count(body, "Duplicates") == 0
        assert will_send(body) == 1

        second = client.post(
            "/campaigns/volunteers-2026/audience/add",
            data={"kind": "person", "name": "Aisha Duplicate", "email": "aisha.o@example.org"},
            follow_redirects=False,
        )
        assert second.status_code == 303
        body = client.get("/volunteers/campaigns/volunteers-2026").text
        assert "Aisha Duplicate" in body
        assert skip_count(body, "Duplicates") == 1
        assert will_send(body) == 1  # the same email is not sent twice

        third = client.post(
            "/campaigns/volunteers-2026/audience/add",
            data={"kind": "person", "name": "Aisha Okafor", "email": "aisha.o@example.org"},
            follow_redirects=False,
        )
        assert third.status_code == 409
        assert "already on this list" in third.text


def test_add_an_unknown_roster_row_is_refused_and_writes_nothing(monkeypatch):
    monkeypatch.setenv("SGC_ENV", "test")
    store = make_store()
    with make_client(store) as client:
        response = client.post(
            "/campaigns/volunteers-2026/audience/add",
            data={"kind": "person", "name": "Nobody", "email": "nobody@example.org"},
            follow_redirects=False,
        )
        assert response.status_code == 422
        assert "No roster row matches" in response.text
        assert store.writes == []
        assert store.rows[0]["members"] == []


# ---------------------------------------------------------------------------
# 7.3 · the card order
# ---------------------------------------------------------------------------


def test_skip_card_lists_five_reasons_in_order_then_the_total(monkeypatch):
    monkeypatch.setenv("SGC_ENV", "test")
    store = make_store(
        [{"kind": "person", "id": "p1"}, {"kind": "person", "id": "p3"}],
        outreach_rows=[other_send("dana.w@example.org")],
    )
    with make_client(store) as client:
        body = client.get("/volunteers/campaigns/volunteers-2026").text
    labels = [
        "Bounced back",
        "Duplicates",
        "Already contacted",
        "Unsubscribed",
        "No email address",
        "Will actually send",
    ]
    positions = [body.index(label) for label in labels]
    assert positions == sorted(positions)
    assert skip_count(body, "No email address") == 1
    assert will_send(body) == 1


# ---------------------------------------------------------------------------
# 7.4 · arithmetic identity, route-side (the fuzz test is above)
# ---------------------------------------------------------------------------


def test_displayed_numbers_balance_on_the_rendered_tab(monkeypatch):
    monkeypatch.setenv("SGC_ENV", "test")
    store = make_store(
        [
            {"kind": "person", "id": "p1"},
            {"kind": "person", "id": "p2"},
            {"kind": "person", "id": "p3"},
            {"kind": "person", "id": "p4"},
        ],
        suppressions=[suppression("aisha.o@example.org", "unsubscribe")],
        outreach_rows=[other_send("kevin.z@example.org")],
    )
    with make_client(store) as client:
        body = client.get("/volunteers/campaigns/volunteers-2026").text
    skipped = sum(
        skip_count(body, label)
        for label in (
            "Bounced back",
            "Duplicates",
            "Already contacted",
            "Unsubscribed",
            "No email address",
        )
    )
    assert skip_count(body, "Unsubscribed") == 1
    assert skip_count(body, "Already contacted") == 1
    assert 4 - skipped == will_send(body)
    assert will_send(body) == 1


# ---------------------------------------------------------------------------
# 7.5 / 7.6 · the sub-line and no-email
# ---------------------------------------------------------------------------


def test_already_contacted_sub_line_names_the_campaign_and_date(monkeypatch):
    monkeypatch.setenv("SGC_ENV", "test")
    store = make_store(
        [{"kind": "person", "id": "p4"}],
        outreach_rows=[other_send("dana.w@example.org")],
    )
    with make_client(store) as client:
        body = client.get("/volunteers/campaigns/volunteers-2026").text
    hint = re.search(r"Already contacted</b><span>(.*?)</span>", body, re.S)
    assert hint is not None
    assert "2026 alumni" in hint.group(1)
    assert "2 Sep" in hint.group(1)
    assert skip_count(body, "Already contacted") == 1


def test_no_email_row_appears_under_its_reason_and_not_in_the_send_count(monkeypatch):
    monkeypatch.setenv("SGC_ENV", "test")
    store = make_store([{"kind": "person", "id": "p3"}])
    with make_client(store) as client:
        body = client.get("/volunteers/campaigns/volunteers-2026").text
    assert skip_count(body, "No email address") == 1
    assert will_send(body) == 0


# ---------------------------------------------------------------------------
# 7.8 · removing a member leaves the roster row
# ---------------------------------------------------------------------------


def test_remove_takes_the_row_off_the_list_but_not_the_roster(monkeypatch):
    monkeypatch.setenv("SGC_ENV", "test")
    store = make_store([{"kind": "person", "id": "p1"}, {"kind": "person", "id": "p2"}])
    with make_client(store) as client:
        response = client.post(
            "/campaigns/volunteers-2026/audience/remove",
            data={"ids": ["person:p2"]},
            follow_redirects=False,
        )
        assert response.status_code == 303
        body = client.get("/volunteers/campaigns/volunteers-2026").text
    assert "Kevin Zhao" not in body
    assert [item["id"] for item in store.rows[0]["members"]] == ["p1"]
    assert store.people["p2"] is not None
    assert _full_name(store.people["p2"]) == "Kevin Zhao"


# ---------------------------------------------------------------------------
# 7.9 · the empty state has the two buttons and no zeroed card
# ---------------------------------------------------------------------------


def test_empty_list_shows_add_and_import_but_no_skip_card(monkeypatch):
    monkeypatch.setenv("SGC_ENV", "test")
    with make_client(make_store()) as client:
        body = client.get("/volunteers/campaigns/volunteers-2026").text
        import_form = client.get(
            "/volunteers/campaigns/volunteers-2026?import=1"
        ).text
    assert "No one on this list yet" in body
    assert "Add people" in body
    assert "Import CSV" in body
    assert "Who gets skipped" not in body
    assert "Will actually send" not in body
    assert 'enctype="multipart/form-data"' in import_form
    assert "Preview import" in import_form


def test_add_and_remove_answer_a_panel_fragment_for_javascript(monkeypatch):
    monkeypatch.setenv("SGC_ENV", "test")
    store = make_store()
    with make_client(store) as client:
        added = client.post(
            "/campaigns/volunteers-2026/audience/add",
            data={"kind": "person", "name": "Aisha Okafor", "email": "aisha.o@example.org"},
            headers={"X-Audience": "1"},
        )
        assert added.status_code == 200
        assert added.text.lstrip().startswith('<form id="audience-add"')
        assert "Aisha Okafor" in added.text
        assert "<html" not in added.text.lower()

        removed = client.post(
            "/campaigns/volunteers-2026/audience/remove",
            data={"ids": ["person:p1"]},
            headers={"X-Audience": "1"},
        )
        assert removed.status_code == 200
        assert "Aisha Okafor" not in removed.text


# ---------------------------------------------------------------------------
# Inline field edits (PRD §6.2 / §7.1)
# ---------------------------------------------------------------------------


def test_inline_name_edit_returns_the_cell_and_updates_the_roster(monkeypatch):
    monkeypatch.setenv("SGC_ENV", "test")
    store = make_store([{"kind": "person", "id": "p1"}])
    with make_client(store) as client:
        response = client.post(
            "/campaigns/volunteers-2026/audience/member/p1/field",
            data={"field": "name", "value": "Aisha O."},
            headers={"X-Roster-Cell": "1"},
        )
    assert response.status_code == 200
    assert response.text.lstrip().startswith('<td data-cell="name">')
    assert "Aisha O." in response.text
    assert _full_name(store.people["p1"]) == "Aisha O."
    assert store.writes == ["audience field"]


def test_inline_edit_without_javascript_redirects_back(monkeypatch):
    monkeypatch.setenv("SGC_ENV", "test")
    store = make_store([{"kind": "person", "id": "p1"}])
    with make_client(store) as client:
        response = client.post(
            "/campaigns/volunteers-2026/audience/member/p1/field",
            data={
                "field": "email",
                "value": "new@example.org",
                "next": "/volunteers/campaigns/volunteers-2026",
            },
            follow_redirects=False,
        )
    assert response.status_code == 303
    assert response.headers["location"] == "/volunteers/campaigns/volunteers-2026"


def test_invalid_email_with_javascript_returns_the_old_cell(monkeypatch):
    monkeypatch.setenv("SGC_ENV", "test")
    store = make_store([{"kind": "person", "id": "p1"}])
    with make_client(store) as client:
        response = client.post(
            "/campaigns/volunteers-2026/audience/member/p1/field",
            data={"field": "email", "value": "not-an-email"},
            headers={"X-Roster-Cell": "1"},
        )
    assert response.status_code == 422
    assert response.text.lstrip().startswith('<td data-cell="email">')
    assert "aisha.o@example.org" in response.text
    assert store.writes == []


# ---------------------------------------------------------------------------
# CSV import: dry run, then apply
# ---------------------------------------------------------------------------


IMPORT_CSV = (
    "Name,Email\n"
    "Aisha Okafor,aisha.o@example.org\n"
    "Nobody Here,nobody@example.org\n"
    "Aisha Okafor,aisha.o@example.org\n"
)


def test_csv_import_shows_the_diff_and_writes_nothing_until_apply(monkeypatch):
    monkeypatch.setenv("SGC_ENV", "test")
    store = make_store()
    with make_client(store) as client:
        response = client.post(
            "/campaigns/volunteers-2026/audience/from-import",
            files={"file": ("audience.csv", IMPORT_CSV, "text/csv")},
        )
        assert response.status_code == 200
        body = response.text
        assert "Import preview" in body
        assert "Aisha Okafor" in body
        assert "nobody@example.org" in body
        assert "not on the roster" in body
        assert "will be added" in body
        assert store.rows[0]["members"] == []

        applied = client.post(
            "/campaigns/volunteers-2026/audience/from-import/apply",
            data={"raw": IMPORT_CSV},
            follow_redirects=False,
        )
        assert applied.status_code == 303
        assert "imported=1" in applied.headers["location"]
        assert [item["id"] for item in store.rows[0]["members"]] == ["p1"]
        body = client.get(applied.headers["location"]).text
        assert "Import applied" in body
        assert "Aisha Okafor" in body


def test_import_rejects_a_file_without_a_header(monkeypatch):
    monkeypatch.setenv("SGC_ENV", "test")
    store = make_store()
    with make_client(store) as client:
        response = client.post(
            "/campaigns/volunteers-2026/audience/from-import",
            files={"file": ("audience.csv", "", "text/csv")},
        )
    assert response.status_code == 400
    assert "empty" in response.text.lower()
    assert store.writes == []


def test_unknown_campaign_is_a_404(monkeypatch):
    monkeypatch.setenv("SGC_ENV", "test")
    with make_client(make_store()) as client:
        response = client.get("/volunteers/campaigns/no-such-campaign")
    assert response.status_code == 404


# ---------------------------------------------------------------------------
# Repository-level promises: delete keeps the list; remove keeps the roster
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
            for operator, value in expected.items():
                if operator == "$in" and actual not in value:
                    return False
                if operator == "$nin" and actual in value:
                    return False
                if operator == "$exists" and (actual is not None) != value:
                    return False
                if operator == "$gt" and not (actual is not None and actual > value):
                    return False
        elif actual != expected:
            return False
    return True


class FakeCursor:
    def __init__(self, documents: list[dict[str, Any]]) -> None:
        self.documents = documents

    def sort(self, spec: list[tuple[str, int]]) -> "FakeCursor":
        for key, direction in reversed(spec):
            self.documents.sort(
                key=lambda row: (row.get(key) is None, row.get(key)),
                reverse=direction < 0,
            )
        return self

    def limit(self, count: int) -> "FakeCursor":
        self.documents = self.documents[:count]
        return self

    def skip(self, count: int) -> "FakeCursor":
        self.documents = self.documents[count:]
        return self

    def __iter__(self):
        return iter(self.documents)


class FakeCollection:
    """Only the operations the audience repo tests call."""

    def __init__(self, documents: Optional[list[dict[str, Any]]] = None) -> None:
        self.documents = [dict(document) for document in documents or []]

    def find_one(
        self, query: Optional[dict[str, Any]] = None, projection: Any = None
    ) -> Optional[dict[str, Any]]:
        for document in self.documents:
            if _matches(document, query or {}):
                return document
        return None

    def find(self, query: Optional[dict[str, Any]] = None, projection: Any = None):
        return FakeCursor(
            [
                dict(document)
                for document in self.documents
                if _matches(document, query or {})
            ]
        )

    def insert_one(self, document: dict[str, Any]) -> SimpleNamespace:
        stored = dict(document)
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
                for key in update.get("$unset", {}):
                    document.pop(key, None)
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


@pytest.fixture()
def repo_fakes(monkeypatch):
    campaigns_coll = FakeCollection()
    people_coll = FakeCollection()
    organizations_coll = FakeCollection()
    outreach_coll = FakeCollection()
    suppressions_coll = FakeCollection()
    settings_coll = FakeCollection()
    runs_coll = FakeCollection()
    monkeypatch.setattr(campaigns_repo, "_coll", lambda: campaigns_coll)
    monkeypatch.setattr(people_repo, "_coll", lambda: people_coll)
    monkeypatch.setattr(orgs_repo, "_coll", lambda: organizations_coll)
    monkeypatch.setattr(outreach_repo, "_coll", lambda: outreach_coll)
    monkeypatch.setattr(suppressions_repo, "_coll", lambda: suppressions_coll)
    monkeypatch.setattr(settings_repo, "_coll", lambda: settings_coll)
    monkeypatch.setattr(runs_repo, "_coll", lambda: runs_coll)
    return SimpleNamespace(
        campaigns=campaigns_coll,
        people=people_coll,
        organizations=organizations_coll,
        outreach=outreach_coll,
        suppressions=suppressions_coll,
        settings=settings_coll,
        runs=runs_coll,
    )


def _seed_campaign(
    repo_fakes: SimpleNamespace, person_id: ObjectId, **overrides: Any
) -> None:
    repo_fakes.people.insert_one(
        {
            "_id": person_id,
            "name": {"full": "Aisha Okafor"},
            "name_normalized": "aisha okafor",
            "roles": ["volunteer"],
            "emails": [
                {
                    "address": "aisha.o@example.org",
                    "address_normalized": "aisha.o@example.org",
                    "status": "unverified",
                }
            ],
        }
    )
    document = {
        "slug": "volunteers-2026",
        "name": "2026 volunteers",
        "kind": "volunteer_recruitment",
        "status": "draft",
        "year": 2026,
        "list_id": "list-volunteers-2026",
        "list_name": "2026 volunteers",
        "members": [{"kind": "person", "id": person_id}],
        "created_at": NOW,
        "updated_at": NOW,
        "schema_version": 1,
    }
    document.update(overrides)
    repo_fakes.campaigns.insert_one(document)


def test_deleting_a_campaign_keeps_the_list_record_and_its_members(repo_fakes):
    """The PRD 43 §7.4 binding PRD 44 closes: list outlives the campaign."""
    person_id = ObjectId()
    _seed_campaign(repo_fakes, person_id)
    campaigns_repo.save_list(
        "list-volunteers-2026",
        "2026 volunteers",
        source="manual",
        campaign_slug="volunteers-2026",
        members=[{"kind": "person", "id": person_id}],
    )

    campaigns_repo.delete_campaign("volunteers-2026", confirm=True)

    assert campaigns_repo.get_campaign("volunteers-2026") is None
    record = campaigns_repo.get_list("list-volunteers-2026")
    assert record is not None
    assert record["id"] == "list-volunteers-2026"
    assert record["name"] == "2026 volunteers"
    assert record["members"] == [{"kind": "person", "id": person_id}]
    assert people_repo.get_person(person_id) is not None


def test_removing_a_member_leaves_the_person_on_the_roster(repo_fakes):
    person_id = ObjectId()
    _seed_campaign(repo_fakes, person_id)

    store = CampaignStore()
    view = store.audience_remove("volunteers-2026", [f"person:{person_id}"])

    assert view["audience"] == 0
    assert campaigns_repo.get_campaign("volunteers-2026")["members"] == []
    assert people_repo.get_person(person_id) is not None
    assert people_repo.get_person(person_id)["name"]["full"] == "Aisha Okafor"


def test_audience_mutations_write_one_run_each(repo_fakes):
    person_id = ObjectId()
    _seed_campaign(repo_fakes, person_id)
    store = CampaignStore()
    store.audience_update_field("volunteers-2026", str(person_id), "name", "Renamed")
    store.audience_remove("volunteers-2026", [f"person:{person_id}"])
    kinds = [row["kind"] for row in repo_fakes.runs.documents]
    assert kinds == ["campaign.audience.field", "campaign.audience.remove"]
    assert all(row["status"] == "ok" for row in repo_fakes.runs.documents)


# ---------------------------------------------------------------------------
# Schema: the field and the audit kinds actually exist
# ---------------------------------------------------------------------------


def test_schema_declares_members_and_the_audience_run_kinds():
    from sgc.schema import CAMPAIGNS, RUNS

    properties = CAMPAIGNS.validator["$jsonSchema"]["properties"]
    assert "members" in properties
    item = properties["members"]["items"]
    assert item["properties"]["kind"]["enum"] == ["person", "org"]
    assert set(
        [
            "campaign.audience.add",
            "campaign.audience.remove",
            "campaign.audience.field",
            "campaign.audience.import",
        ]
    ).issubset(set(RUNS.enums["kind"]))
