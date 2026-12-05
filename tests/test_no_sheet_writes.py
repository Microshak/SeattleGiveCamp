"""PRD 26: dry runs must never touch Google Sheets."""

from __future__ import annotations

import argparse

import pytest

from GMailer import clean_bounces, send_org_emails
from sgc.repo import campaigns, organizations, suppressions


def test_send_dry_run_does_not_use_gspread(test_db, monkeypatch):
    campaigns.upsert_campaign(
        {
            "slug": "canary-2026",
            "name": "Canary",
            "kind": "nonprofit_applications",
            "year": 2026,
            "status": "active",
            "audience": {"kinds": ["nonprofit"]},
        }
    )
    organizations.upsert_org("nonprofit", "Canary", emails=["canary@example.test"])

    import gspread

    def blow_up(*args, **kwargs):
        raise AssertionError("gspread must not be called from a Mongo dry-run")

    monkeypatch.setattr(gspread, "service_account", blow_up)
    rc = send_org_emails.main(
        ["default", "--campaign", "canary-2026", "--limit", "1", "--dry-run", "--backend", "mongo"]
    )
    assert rc == 0


def test_clean_bounces_dry_run_records_nothing(test_db, monkeypatch):
    fake = [
        {
            "uid": "1",
            "subject": "Delivery Status Notification (Failure)",
            "sender": "mailer-daemon@googlemail.com",
            "body": "Final-Recipient: rfc822; bounced@example.test",
            "bounced_address": "bounced@example.test",
        }
    ]
    monkeypatch.setattr(clean_bounces, "find_bounce_emails", lambda config, days_back=30: fake)
    args = argparse.Namespace(days=30, dry_run=True, max_delete=0)
    result = clean_bounces.run_profile("alumn", args)
    assert result is not None
    assert result["suppressed"] == 1
    assert suppressions.get_suppression("bounced@example.test") is None
