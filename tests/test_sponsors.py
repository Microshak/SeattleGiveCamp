"""PRD 51 · the sponsor pipeline, its agreements and the benefits still owed.

Every test is offline: the route is given an in-memory store, so no Mongo
connection, network request or send is made.  The rows below are a labelled
test fixture — invented names and numbers chosen to make the roll-up maths
checkable, never a sample of the real sponsor list.

The one live test at the bottom uses the repository against ``sgc_test`` and
skips when MongoDB is unavailable or remote (the existing ``test_db`` fixture),
so ``pytest -q`` passes with no database.
"""

from __future__ import annotations

import csv
import io
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import pytest
from fastapi.testclient import TestClient
from pymongo.errors import PyMongoError

from app import sponsor_stores
from app.main import create_app
from app.sponsor_stores import get_sponsor_store
from sgc import enums, facts
from sgc.repo import organizations as orgs_repo
from sgc.repo import sponsors as sponsors_repo
from sgc.repo.sponsors import SponsorError
from sgc.schema import COLLECTIONS

REPO_ROOT = Path(__file__).resolve().parents[1]
FACTS_FIXTURE = Path(__file__).resolve().parent / "fixtures" / "facts.yaml"

#: A test clock, not an event fact: it only makes the signing dates stable.
SIGNED = datetime(2026, 12, 2, tzinfo=timezone.utc)
DELIVERED = datetime(2026, 12, 3, tzinfo=timezone.utc)


# ---------------------------------------------------------------------------
# The offline fixture
# ---------------------------------------------------------------------------


def make_org(
    org_id: str,
    name: str,
    stage: str = "",
    *,
    domain: str = "",
    contact: Optional[dict[str, str]] = None,
    city: str = "",
) -> dict[str, Any]:
    org: dict[str, Any] = {
        "_id": org_id,
        "kind": "sponsor_prospect",
        "name": name,
        "name_normalized": name.lower(),
        "domain_normalized": domain,
        "contact": dict(contact or {}),
        "pipeline": {},
    }
    if stage:
        org["pipeline"]["stage"] = stage
    if city:
        org["address"] = {"city": city, "state": "WA"}
    return org


def make_benefit(
    key: str,
    *,
    delivered_at: Optional[datetime] = None,
    evidence: str = "",
) -> dict[str, Any]:
    return {
        "key": key,
        "label": sponsors_repo.BENEFIT_LABELS[key],
        "promised_by": "Mike",
        "delivered_at": delivered_at,
        "evidence": evidence,
    }


def make_agreement(
    agreement_id: str,
    org_id: str,
    tier: str,
    amount: Optional[int],
    *,
    signed_on: Optional[datetime] = SIGNED,
    benefits: Optional[list[dict[str, Any]]] = None,
) -> dict[str, Any]:
    return {
        "_id": agreement_id,
        "org_id": org_id,
        "tier": tier,
        "amount": amount,
        "signed_on": signed_on,
        "invoice_status": "sent",
        "payment_status": "paid" if tier else "unpaid",
        "benefits": list(benefits or []),
    }


def sponsor_rows() -> list[dict[str, Any]]:
    return [
        make_org("o1", "Northwind Labs", "prospect", domain="northwind.test"),
        make_org("o2", "Contoso", "contacted", domain="contoso.test"),
        make_org("o3", "Fabrikam", "negotiating", domain="fabrikam.test"),
        make_org(
            "o4",
            "Tailspin Toys",
            "signed",
            domain="tailspin.test",
            contact={"name": "Dana Reyes", "title": "Corporate Social Responsibility"},
        ),
        make_org("o5", "Wingtip", "paid", domain="wingtip.test"),
        make_org("o6", "Adventure Works", "fulfilled", domain="adventure.test"),
        make_org("o7", "Litware", "signed", domain="litware.test"),
    ]


def agreement_rows() -> list[dict[str, Any]]:
    return [
        # Two promises are still owed here.
        make_agreement(
            "a1",
            "o4",
            "Platinum",
            5000,
            benefits=[
                make_benefit("logo_shirt"),
                make_benefit(
                    "logo_site",
                    delivered_at=DELIVERED,
                    evidence="https://example.test/tailspin",
                ),
                make_benefit("social_post"),
            ],
        ),
        # One here: 3 owed from 2 sponsors in total.
        make_agreement(
            "a2",
            "o5",
            "Gold",
            2500,
            benefits=[
                make_benefit("logo_shirt"),
                make_benefit("social_post", delivered_at=DELIVERED, evidence="post"),
            ],
        ),
        # Nothing owed: the logo file is on record, so the shirt CSV says y.
        make_agreement(
            "a3",
            "o6",
            "Silver",
            1000,
            benefits=[
                make_benefit(
                    "logo_shirt", delivered_at=DELIVERED, evidence="adventure.svg"
                ),
                make_benefit(
                    "social_post", delivered_at=DELIVERED, evidence="post"
                ),
            ],
        ),
    ]


class FakeSponsorStore:
    """The real store's method surface over the fixture rows."""

    def __init__(
        self,
        sponsors: Optional[list[dict[str, Any]]] = None,
        agreements: Optional[list[dict[str, Any]]] = None,
    ) -> None:
        self.rows = [dict(row) for row in (sponsors if sponsors is not None else sponsor_rows())]
        self.agreements_rows = [
            dict(row) for row in (agreements if agreements is not None else agreement_rows())
        ]
        self.writes: list[str] = []

    def sponsors(self) -> list[dict[str, Any]]:
        return self.rows

    def agreements(self) -> list[dict[str, Any]]:
        return self.agreements_rows

    def _org(self, org_id: str) -> dict[str, Any]:
        for row in self.rows:
            if str(row.get("_id")) == org_id:
                return row
        raise SponsorError("not_found", f"No sponsor has the id {org_id}.")

    def agreement_for(self, org_id: str) -> Optional[dict[str, Any]]:
        return next(
            (
                row
                for row in self.agreements_rows
                if str(row.get("org_id")) == org_id
            ),
            None,
        )

    def agreement(self, agreement_id: str) -> Optional[dict[str, Any]]:
        return next(
            (
                row
                for row in self.agreements_rows
                if str(row.get("_id")) == agreement_id
            ),
            None,
        )

    def set_stage(self, org_id: str, stage: str) -> dict[str, Any]:
        org = self._org(org_id)
        current = sponsors_repo.stage_of(org)
        if stage not in sponsors_repo.SPONSOR_STAGES:
            raise SponsorError(
                "invalid_stage",
                f"Unknown sponsor stage {stage!r}.",
                legal_next=sponsors_repo.next_stages(current),
            )
        legal = sponsors_repo.next_stages(current)
        if stage != current and stage not in legal:
            raise SponsorError(
                "invalid_transition",
                f"Cannot go from {current} to {stage}.",
                legal_next=legal,
            )
        org.setdefault("pipeline", {})["stage"] = stage
        self.writes.append(f"stage {org_id} {stage}")
        return {
            "org": org,
            "org_id": org_id,
            "from_stage": current,
            "stage": stage,
            "legal_next": list(sponsors_repo.next_stages(stage)),
            "run_id": "fake-run",
        }

    def mark_benefit(self, agreement_id: str, key: str, evidence: str) -> dict[str, Any]:
        return self._set_benefit(agreement_id, key, evidence, undo=False)

    def undo_benefit(self, agreement_id: str, key: str) -> dict[str, Any]:
        return self._set_benefit(agreement_id, key, "", undo=True)

    def _set_benefit(
        self, agreement_id: str, key: str, evidence: str, *, undo: bool
    ) -> dict[str, Any]:
        agreement = self.agreement(agreement_id)
        if agreement is None:
            raise SponsorError("not_found", "No agreement.")
        if key not in sponsors_repo.BENEFIT_KEYS:
            raise SponsorError("invalid_benefit", "Unknown benefit.")
        benefit = sponsors_repo.benefit_for(agreement, key)
        if benefit is None:
            raise SponsorError("unknown_benefit", "That benefit is not on the agreement.")
        if not undo and not evidence.strip():
            raise SponsorError("evidence_required", "Evidence is required.")
        benefit["delivered_at"] = None if undo else datetime.now(timezone.utc)
        benefit["evidence"] = "" if undo else evidence.strip()
        self.writes.append(f"benefit {agreement_id} {key} {'undone' if undo else 'ticked'}")
        return agreement


@pytest.fixture()
def store() -> FakeSponsorStore:
    return FakeSponsorStore()


@pytest.fixture()
def client(monkeypatch, store):
    monkeypatch.setenv("SGC_ENV", "test")
    monkeypatch.setenv("SGC_FACTS_PATH", str(FACTS_FIXTURE))
    facts.clear_cache()
    sponsor_stores.reset_owed()
    application = create_app()
    application.dependency_overrides[get_sponsor_store] = lambda: store
    with TestClient(application) as test_client:
        yield test_client
    sponsor_stores.reset_owed()
    facts.clear_cache()


# ---------------------------------------------------------------------------
# Page helpers
# ---------------------------------------------------------------------------


def board_chunk(body: str, stage: str) -> str:
    """The rendered column for one stage, header included."""
    marker = body.index(f'data-stage="{stage}" data-count=')
    start = body.rfind('<div class="col"', 0, marker)
    end = body.find('<div class="col" data-stage=', marker)
    return body[start : end if end != -1 else len(body)]


def pane_chunk(body: str) -> str:
    """The selected sponsor's right pane, excluding the cards beside it."""
    start = body.index('id="sponsor"')
    end = body.index("Why benefits matter", start)
    return body[start:end]


def benefit_chunk(pane: str, key: str) -> str:
    start = pane.index(f'data-benefit="{key}"')
    start = pane.rfind('<div class="check', 0, start)
    end = pane.find('<div class="check', start + 1)
    return pane[start : end if end != -1 else len(pane)]


# ---------------------------------------------------------------------------
# §7.1 — every sponsor, grouped, with per-column counts
# ---------------------------------------------------------------------------


def test_board_groups_every_sponsor_by_stage_with_counts(client):
    body = client.get("/money/sponsors").text
    counts = dict(
        re.findall(r'data-stage="([^"]+)" data-count="(\d+)"', body)
    )
    assert counts == {
        "prospect": "1",
        "contacted": "1",
        "negotiating": "1",
        "signed": "2",
        "paid": "1",
        "fulfilled": "1",
    }
    expected = {
        "prospect": ["Northwind Labs"],
        "contacted": ["Contoso"],
        "negotiating": ["Fabrikam"],
        "signed": ["Tailspin Toys", "Litware"],
        "paid": ["Wingtip"],
        "fulfilled": ["Adventure Works"],
    }
    for stage, names in expected.items():
        chunk = board_chunk(body, stage)
        for name in names:
            assert name in chunk, f"{name} is not in the {stage} column"
    # Every sponsor appears exactly once on the board, even the one with no
    # agreement.
    board = body.split('<div class="board ', 1)[1].split('<div class="grid g2"', 1)[0]
    for name in ("Northwind Labs", "Tailspin Toys", "Litware", "Adventure Works"):
        assert board.count(name) == 1


# ---------------------------------------------------------------------------
# §7.2 — the pane shows amount, tier and ticked/unticked benefits
# ---------------------------------------------------------------------------


def test_selecting_a_sponsor_shows_its_agreement_and_checklist(client):
    body = client.get("/money/sponsors?org=o4").text
    pane = pane_chunk(body)
    assert "Tailspin Toys" in pane
    assert "Platinum" in pane
    assert "$5,000" in pane
    assert "Dana Reyes · Corporate Social Responsibility" in pane
    assert "from facts.yaml" in pane
    # Two rows ticked, two still owed (logo_site is the delivered one).
    assert benefit_chunk(pane, "logo_site").startswith(
        '<div class="check done benefit-check"'
    )
    assert benefit_chunk(pane, "logo_shirt").startswith(
        '<div class="check benefit-check"'
    )
    assert "https://example.test/tailspin" in benefit_chunk(pane, "logo_site")


def test_the_default_selection_is_a_sponsor_that_owes_something(client):
    pane = pane_chunk(client.get("/money/sponsors").text)
    assert "Tailspin Toys" in pane
    assert "Benefits owed" in pane


# ---------------------------------------------------------------------------
# §7.3 — marking a benefit stores time + evidence and lowers the count
# ---------------------------------------------------------------------------


def test_marking_a_benefit_delivered_stores_timestamp_evidence_and_lowers_owed(
    client, store
):
    response = client.post(
        "/agreements/a1/benefit/logo_shirt",
        data={"evidence": "tailspin-logo.svg"},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert response.headers["location"].startswith(
        "/money/sponsors?org=o4&delivered=logo_shirt"
    )

    agreement = store.agreement("a1")
    benefit = sponsors_repo.benefit_for(agreement, "logo_shirt")
    assert isinstance(benefit["delivered_at"], datetime)
    assert benefit["evidence"] == "tailspin-logo.svg"
    assert sponsors_repo.owed_summary(store.sponsors(), store.agreements())[
        "benefits"
    ] == 2

    body = client.get("/money/sponsors?org=o4").text
    assert "2 benefits owed" in body
    assert '<span class="count warn">2</span>' in body
    assert "tailspin-logo.svg" in pane_chunk(body)


def test_undo_clears_the_evidence_and_puts_the_benefit_back_in_the_rollup(client, store):
    client.post(
        "/agreements/a1/benefit/logo_shirt",
        data={"evidence": "tailspin-logo.svg"},
    )
    response = client.post(
        "/agreements/a1/benefit/logo_shirt",
        data={"undo": "1"},
        follow_redirects=False,
    )
    assert response.status_code == 303
    benefit = sponsors_repo.benefit_for(store.agreement("a1"), "logo_shirt")
    assert benefit["delivered_at"] is None
    assert benefit["evidence"] == ""
    assert sponsors_repo.owed_summary(store.sponsors(), store.agreements())[
        "benefits"
    ] == 3


def test_delete_undoes_the_same_benefit_over_the_api(client, store):
    client.post(
        "/agreements/a1/benefit/logo_shirt",
        data={"evidence": "tailspin-logo.svg"},
    )
    response = client.delete("/agreements/a1/benefit/logo_shirt")
    assert response.status_code == 200
    payload = response.json()
    assert payload["action"] == "undone"
    assert payload["delivered_at"] is None
    assert sponsors_repo.benefit_for(store.agreement("a1"), "logo_shirt")[
        "delivered_at"
    ] is None


def test_marking_without_evidence_is_refused(client, store):
    response = client.post(
        "/agreements/a1/benefit/logo_shirt",
        data={"evidence": ""},
        headers={"accept": "application/json"},
    )
    assert response.status_code == 400
    assert response.json()["code"] == "evidence_required"
    assert sponsors_repo.benefit_for(store.agreement("a1"), "logo_shirt")[
        "delivered_at"
    ] is None


# ---------------------------------------------------------------------------
# §7.4 — the roll-up matches the sum, in the badge and on the page
# ---------------------------------------------------------------------------


def test_owed_rollup_matches_the_sum_of_undelivered_signed_benefits(client):
    owed = sponsors_repo.owed_summary(sponsor_rows(), agreement_rows())
    assert owed["benefits"] == 3
    assert owed["sponsors"] == 2
    assert owed["by_org"] == {"o4": 2, "o5": 1}

    body = client.get("/money/sponsors").text
    assert "3 benefits owed" in body
    assert "from 2 signed sponsors" in body
    assert '<span class="count warn">3</span>' in body


def test_the_rollup_ignores_unsigned_agreements_and_counts_signed_dates():
    """An agreement whose sponsor has not signed is not owed yet.

    Two signs of "signed" are treated the same: the sponsor's stage and the
    agreement's own signing date.  This is the interpretation in
    ``sgc.repo.sponsors.is_signed``.
    """
    sponsors = [
        make_org("p1", "Still Asking", "negotiating"),
        make_org("p2", "Paper Signed", "negotiating"),
        make_org("p3", "Staged Signed", "signed"),
    ]
    agreements = [
        make_agreement(
            "u1",
            "p1",
            "Gold",
            2500,
            signed_on=None,
            benefits=[make_benefit("booth")],
        ),
        make_agreement(
            "u2",
            "p2",
            "Gold",
            2500,
            benefits=[make_benefit("booth")],
        ),
        make_agreement(
            "u3",
            "p3",
            "Gold",
            2500,
            signed_on=None,
            benefits=[make_benefit("booth"), make_benefit("social_post")],
        ),
    ]
    owed = sponsors_repo.owed_summary(sponsors, agreements)
    assert owed["benefits"] == 3
    assert owed["sponsors"] == 2
    assert "p1" not in owed["by_org"]


def test_empty_install_is_a_deliberate_empty_board(client):
    empty = FakeSponsorStore([], [])
    application = create_app()
    application.dependency_overrides[get_sponsor_store] = lambda: empty
    with TestClient(application) as test_client:
        body = test_client.get("/money/sponsors").text
    assert "0 benefits owed" in body
    assert body.count('data-stage="') >= 6
    assert "No sponsor prospects yet." in body
    assert "No agreement yet." not in body


class BrokenSponsorStore:
    """A store whose database read fails, like a stopped local MongoDB."""

    def sponsors(self) -> list[dict[str, Any]]:
        raise PyMongoError("connection refused")

    def agreements(self) -> list[dict[str, Any]]:  # pragma: no cover - unreached
        raise AssertionError("agreements must not be read after sponsors failed")


def test_a_dead_database_keeps_the_last_honest_rollup_and_claims_no_zero(
    monkeypatch,
):
    monkeypatch.setenv("SGC_ENV", "test")
    monkeypatch.setenv("SGC_FACTS_PATH", str(FACTS_FIXTURE))
    facts.clear_cache()
    sponsor_stores.remember_owed(4)
    application = create_app()
    application.dependency_overrides[get_sponsor_store] = lambda: BrokenSponsorStore()
    with TestClient(application) as test_client:
        response = test_client.get("/money/sponsors")
    body = response.text
    sponsor_stores.reset_owed()
    facts.clear_cache()
    assert response.status_code == 200
    assert "The board is empty because the database is not answering." in body
    assert "0 benefits owed" not in body
    # The sidebar badge keeps the last count the board actually computed.
    assert '<span class="count warn">4</span>' in body


# ---------------------------------------------------------------------------
# §7.5 — the amount comes from facts.yaml
# ---------------------------------------------------------------------------


def test_tier_amount_comes_from_facts_and_changes_without_code(
    client, monkeypatch, tmp_path
):
    body = client.get("/money/sponsors?org=o4").text
    assert "<b>$5,000</b>" in body

    changed = tmp_path / "facts.yaml"
    changed.write_text(
        FACTS_FIXTURE.read_text(encoding="utf-8").replace(
            "amount: 5000", "amount: 6000", 1
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("SGC_FACTS_PATH", str(changed))
    facts.clear_cache()

    body = client.get("/money/sponsors?org=o4").text
    assert "<b>$6,000</b>" in body
    assert "from facts.yaml" in body


def test_tier_amount_matches_case_insensitively_and_falls_back_honestly():
    tiers = [{"name": "Platinum", "amount": 5000}]
    assert sponsor_stores.tier_amount(tiers, "platinum") == 5000
    assert sponsor_stores.tier_amount(tiers, "Bronze") is None
    assert sponsor_stores.amount_for({"tier": "Gold", "amount": 1234}, tiers) == 1234


# ---------------------------------------------------------------------------
# §7.6 — a sponsor with no agreement says so and cannot tick a benefit
# ---------------------------------------------------------------------------


def test_a_sponsor_with_no_agreement_shows_why_the_checklist_is_disabled(client):
    body = client.get("/money/sponsors?org=o7").text
    pane = pane_chunk(body)
    assert "No agreement yet." in pane
    assert "no agreement yet" in pane
    assert 'disabled title="No agreement yet"' in pane
    assert "/benefit/" not in pane
    assert "Litware" in pane


def test_a_direct_benefit_post_with_no_agreement_is_a_404(client):
    response = client.post(
        "/agreements/missing/benefit/logo_shirt",
        data={"evidence": "x"},
        headers={"accept": "application/json"},
    )
    assert response.status_code == 404
    assert response.json()["code"] == "not_found"


# ---------------------------------------------------------------------------
# §7.7 — legal moves only, illegal ones are 409 + the legal set
# ---------------------------------------------------------------------------


def test_an_illegal_stage_move_is_a_409_with_the_legal_next_stages(client, store):
    response = client.post(
        "/money/sponsors/o2/stage",
        data={"stage": "signed"},
        headers={"accept": "application/json"},
    )
    assert response.status_code == 409
    payload = response.json()
    assert payload["code"] == "invalid_transition"
    assert payload["legal_next"] == ["negotiating"]
    assert store._org("o2")["pipeline"]["stage"] == "contacted"


def test_a_legal_stage_move_is_stored_and_audited_by_the_store(client, store):
    response = client.post(
        "/money/sponsors/o2/stage",
        data={"stage": "negotiating"},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert response.headers["location"].endswith("&moved=negotiating")
    assert store._org("o2")["pipeline"]["stage"] == "negotiating"


def test_an_unknown_stage_and_an_unknown_sponsor_are_refused(client):
    unknown = client.post(
        "/money/sponsors/o2/stage",
        data={"stage": "bought"},
        headers={"accept": "application/json"},
    )
    assert unknown.status_code == 400
    assert unknown.json()["code"] == "invalid_stage"
    missing = client.post(
        "/money/sponsors/nope/stage",
        data={"stage": "contacted"},
        headers={"accept": "application/json"},
    )
    assert missing.status_code == 404


def test_the_next_stage_is_the_only_one_offered_in_the_pane(client):
    pane = pane_chunk(client.get("/money/sponsors?org=o4").text)
    assert '<option value="paid">Paid</option>' in pane
    assert '<option value="fulfilled"' not in pane


# ---------------------------------------------------------------------------
# §7.8 — the shirt printer's CSV
# ---------------------------------------------------------------------------


def test_csv_lists_signed_sponsors_with_tier_amount_and_logo_flag(client):
    response = client.get("/money/sponsors.csv")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert "attachment" in response.headers["content-disposition"]
    rows = list(csv.reader(io.StringIO(response.text)))
    assert rows[0] == ["name", "tier", "amount", "logo_on_file"]
    assert ["Tailspin Toys", "Platinum", "5000", "n"] in rows
    assert ["Wingtip", "Gold", "2500", "n"] in rows
    assert ["Adventure Works", "Silver", "1000", "y"] in rows
    # Litware is signed but has no agreement, so there is nothing to print.
    assert all(row[0] != "Litware" for row in rows[1:])
    assert all(row[3] in ("y", "n") for row in rows[1:])


def test_csv_is_one_page_not_a_paginated_view(client):
    response = client.get("/money/sponsors.csv")
    assert "page" not in response.text.splitlines()[0]
    assert len(response.text.splitlines()) == 4  # header + the three agreements


# ---------------------------------------------------------------------------
# The screen is in the shell and the nav
# ---------------------------------------------------------------------------


def test_sponsors_link_is_active_and_the_badge_shows_the_rollup(client):
    body = client.get("/money/sponsors").text
    assert '<a class="nav-item active" href="/money/sponsors">' in body
    assert (
        '<span class="count warn">3</span></a>' in body
        or '<span class="count warn">3</span>' in body
    )


# ---------------------------------------------------------------------------
# Schema and pure stage maths
# ---------------------------------------------------------------------------


def test_schema_defines_the_agreement_collection_and_its_unique_org_index():
    spec = COLLECTIONS["sponsorship_agreements"]
    assert [index.name for index in spec.indexes] == ["ix_sponsor_agreement_org"]
    assert spec.indexes[0].keys == (("org_id", 1),)
    assert spec.indexes[0].unique is True
    assert "org_id" in spec.validator["$jsonSchema"]["required"]
    assert spec.validator["$jsonSchema"]["properties"]["benefits"]["items"][
        "properties"
    ]["key"]["enum"] == list(enums.BENEFIT_KEYS)


def test_sponsor_stages_and_benefit_keys_are_the_prd_sets():
    assert enums.SPONSOR_STAGES == (
        "prospect",
        "contacted",
        "negotiating",
        "signed",
        "paid",
        "fulfilled",
    )
    assert enums.BENEFIT_KEYS == (
        "logo_shirt",
        "logo_site",
        "social_post",
        "booth",
        "email_mention",
        "program_ad",
        "other",
    )
    # The organization validator must accept the new stage values.
    stage_enum = COLLECTIONS["organizations"].validator["$jsonSchema"]["properties"][
        "pipeline"
    ]["properties"]["stage"]["enum"]
    assert "prospect" in stage_enum
    assert "fulfilled" in stage_enum
    # The four imported values stay legal so the 709 rows keep validating.
    assert "not_contacted" in stage_enum
    assert "declined" in stage_enum


def test_stage_transitions_are_forward_only_and_end_at_fulfilled():
    assert sponsors_repo.next_stages("prospect") == ("contacted",)
    assert sponsors_repo.next_stages("signed") == ("paid",)
    assert sponsors_repo.next_stages("fulfilled") == ()
    assert sponsors_repo.next_stages("declined") == ()
    assert sponsors_repo.can_transition("paid", "fulfilled")
    assert not sponsors_repo.can_transition("prospect", "signed")
    assert sponsors_repo.stage_of({"pipeline": {"stage": "not_contacted"}}) == "prospect"
    assert sponsors_repo.stage_of({}) == "prospect"
    assert sponsors_repo.stage_of({"pipeline": {"stage": "declined"}}) == "declined"


def test_benefits_normalise_dedupe_and_order_by_the_enum():
    benefits = sponsors_repo.normalize_benefits(
        ["social_post", {"key": "logo_shirt", "promised_by": "Mike"}, "social_post"]
    )
    assert [item["key"] for item in benefits] == ["logo_shirt", "social_post"]
    assert benefits[0]["label"] == "Logo on the shirt"
    assert benefits[1]["promised_by"] == ""
    with pytest.raises(SponsorError):
        sponsors_repo.normalize_benefits(["not_a_benefit"])


# ---------------------------------------------------------------------------
# Live repository test (skipped when MongoDB is unavailable/remote)
# ---------------------------------------------------------------------------


def test_live_repository_writes_agreement_benefit_and_stage_with_audit_rows(test_db):
    org_id = orgs_repo.upsert_org(
        "sponsor_prospect", "Fixture Sponsor", pipeline={"stage": "signed"}
    )
    agreement = sponsors_repo.create_agreement(
        {
            "org_id": org_id,
            "tier": "Gold",
            "amount": 2500,
            "signed_on": "2026-12-02",
            "benefits": ["logo_shirt", "booth"],
        }
    )
    assert sponsors_repo.agreement_for(org_id)["_id"] == agreement["_id"]
    with pytest.raises(SponsorError) as duplicate:
        sponsors_repo.create_agreement({"org_id": org_id, "tier": "Gold"})
    assert duplicate.value.code == "duplicate_agreement"

    org = orgs_repo.get_org(org_id)
    assert sponsors_repo.owed_summary([org], [agreement])["benefits"] == 2

    marked = sponsors_repo.mark_benefit(
        agreement["_id"], "logo_shirt", "fixture-logo.svg"
    )
    benefit = sponsors_repo.benefit_for(marked, "logo_shirt")
    assert benefit["evidence"] == "fixture-logo.svg"
    assert benefit["delivered_at"] is not None
    assert sponsors_repo.logo_on_file(marked)
    assert sponsors_repo.owed_summary([org], [marked])["benefits"] == 1

    moved = sponsors_repo.set_stage(org_id, "paid")
    assert moved["stage"] == "paid"
    assert orgs_repo.get_org(org_id)["pipeline"]["stage"] == "paid"
    with pytest.raises(SponsorError) as illegal:
        sponsors_repo.set_stage(org_id, "signed")
    assert illegal.value.code == "invalid_transition"
    assert illegal.value.legal_next == ("fulfilled",)

    kinds = [row["kind"] for row in test_db["runs"].find({}).sort("_id", 1)]
    assert "sponsor.stage" in kinds
    assert "sponsor.benefit" in kinds

    undone = sponsors_repo.undo_benefit(agreement["_id"], "logo_shirt")
    assert sponsors_repo.benefit_for(undone, "logo_shirt")["delivered_at"] is None
    assert not sponsors_repo.logo_on_file(undone)
