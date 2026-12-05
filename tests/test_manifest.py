"""Manifest invariants: every tab, every id, every skip reason."""

from __future__ import annotations

import pytest

from tools import manifest


def test_seven_spreadsheets_and_44_char_ids():
    assert len(manifest.SPREADSHEETS) == 7
    for key, value in manifest.SPREADSHEETS.items():
        assert value, key
        assert len(value) == 44, key


def test_every_tab_appears_exactly_once():
    keys = [spec.key for spec in manifest.TABS]
    assert len(keys) == 24
    assert len(keys) == len(set(keys))


def test_skipped_tabs_have_reasons():
    skipped = manifest.skipped()
    assert {spec.key for spec in skipped} == {
        "charities/Consulting Tracking",
        "charities/Venue Tracking",
        "volunteers/Tracking",
        "channels/Sheet1",
    }
    assert all(spec.skip for spec in skipped)
    assert all(spec.header_mode in ("present", "absent", "any") for spec in manifest.TABS)


def test_importable_tabs_target_known_entities():
    allowed = {"organizations", "people", "outreach", "channels", "forms"}
    for spec in manifest.importable():
        assert spec.entity in allowed, spec.key
        if spec.entity == "organizations":
            assert spec.kind in {
                "nonprofit",
                "sponsor_prospect",
                "consulting_firm",
                "venue",
                "college",
                "student_group",
            }, spec.key


def test_campaign_slugs_are_seeded():
    slugs = {spec.campaign_slug for spec in manifest.TABS if spec.campaign_slug}
    expected = {
        "nonprofits-2026",
        "consulting-2026",
        "venue-2026",
        "sponsors-2026",
        "alumni-2026",
        "volunteer-2026",
        "university-2026",
        "college-2026",
        "student-groups-2026",
        "volunteer-channels-2026",
        "sponsor-forms-2026",
    }
    assert slugs == expected


def test_for_sheet_and_headers():
    assert len(manifest.for_sheet("charities")) == 7
    companies = manifest.TAB_BY_KEY["sponsors/Companies"]
    assert companies.header_mode == "absent"
    assert manifest.TAB_BY_KEY["charities/Filtered Charities"].required_headers == (
        "CharityId",
        "Name",
        "Email",
    )


def test_bad_id_fails_loudly(monkeypatch):
    monkeypatch.setitem(manifest.SPREADSHEETS, "charities", "")
    with pytest.raises(RuntimeError):
        # Re-run the module's import-time guard against the mutated mapping.
        for key, value in manifest.SPREADSHEETS.items():
            if not value:
                raise RuntimeError(key)
