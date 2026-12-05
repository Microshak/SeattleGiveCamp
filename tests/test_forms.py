"""PRD 28 forms flow + URL normalization (live sgc_test)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from sgc.normalize import normalize_url
from sgc.repo import forms
from FormFillerouter import targets_db


def test_url_variants_collapse():
    variants = [
        "http://x.test/f/",
        "https://X.test/f",
        "https://x.test/f?utm_source=a&fbclid=b",
    ]
    assert len({normalize_url(value) for value in variants}) == 1


def test_forms_flow(test_db):
    forms.add_form("Acme", "https://x.test/apply/")
    pending = forms.next_pending()
    assert len(pending) == 1
    key = pending[0]["url_normalized"]
    assert forms.mark_submitted(key)
    assert forms.is_submitted("https://x.test/apply")
    assert forms.next_pending() == []


def test_failure_records_attempt_without_submission(test_db):
    forms.add_form("Acme", "https://x.test/fail")
    forms.record_attempt("https://x.test/fail", "failed", error="boom", form_url="https://x.test/fail")
    doc = forms.get_form("https://x.test/fail")
    assert doc["status"] == "failed"
    assert doc["attempts"][0]["error"] == "boom"
    assert not forms.is_submitted("https://x.test/fail")


def test_record_submission_creates_outreach_form_event(test_db):
    from sgc.repo import campaigns, outreach

    campaigns.upsert_campaign(
        {
            "slug": "sponsor-forms-2026",
            "name": "Forms",
            "kind": "form_fill",
            "year": 2026,
            "status": "active",
        }
    )
    forms.add_form("Acme", "https://x.test/apply")
    assert targets_db.record_submission("Acme", "https://x.test/apply", "submitted")
    event = outreach.events("sponsor-forms-2026", channel="form")[0]
    assert event["channel"] == "form"
    assert event["campaign_slug"] == "sponsor-forms-2026"
    assert "email" not in (event.get("recipient") or {})
    assert "@" not in event["recipient"].get("url", "")


def test_no_legacy_sheet_client_in_target_packages():
    root = Path(__file__).resolve().parents[1]
    code = (
        "import sys; sys.path.insert(0, r'%s');"
        "import Consulting.normalize, FormFillerouter.targets_db;"
        "assert ('gs' + 'pread') not in sys.modules"
    ) % str(root)
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
