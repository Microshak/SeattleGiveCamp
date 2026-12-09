"""PRD 26 claim/confirm and bounce tests (live sgc_test)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from GMailer import clean_bounces, send_org_emails
from sgc.repo import campaigns, organizations, outreach, suppressions


def _campaign():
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


def _config():
    return {
        "campaign": "canary-2026",
        "subject": "Test subject",
        "sender_email": "sender@example.test",
        "html_file": "template.html",
        "attachment_file": None,
    }


def test_claim_confirm_and_duplicate_claim(test_db):
    _campaign()
    org_id = organizations.upsert_org("nonprofit", "Canary", emails=["canary@example.test"])
    recipient = {
        "name": "Canary",
        "email": "canary@example.test",
        "email_normalized": "canary@example.test",
        "org_id": org_id,
        "person_id": None,
        "org_kind": "nonprofit",
    }
    claim_id, existing = send_org_emails._claim(_config(), recipient, "2026-12-05")
    assert existing is None
    _claim_id, existing_again = send_org_emails._claim(_config(), recipient, "2026-12-05")
    assert existing_again is not None
    event_key = "claim|canary-2026|canary@example.test|2026-12-05"
    send_org_emails._confirm(event_key, "<msg@seattlegivecamp.org>", 0.5)
    doc = outreach.get_event(event_key)
    assert doc["status"] == "sent"
    assert doc["message"]["message_id"] == "<msg@seattlegivecamp.org>"
    assert outreach.contacted_emails("canary-2026") >= {"canary@example.test"}


def test_stale_claim_becomes_ambiguous_and_not_reselected(test_db):
    _campaign()
    organizations.upsert_org("nonprofit", "Canary Two", emails=["canary2@example.test"])
    outreach.log_event(
        {
            "event_key": "claim|canary-2026|canary2@example.test|2026-12-01",
            "campaign_slug": "canary-2026",
            "channel": "email",
            "status": "queued",
            "at": datetime.now(timezone.utc) - timedelta(minutes=31),
            "recipient": {"email": "canary2@example.test", "email_normalized": "canary2@example.test"},
        }
    )
    expired = send_org_emails._expire_ambiguous("canary-2026")
    assert "canary2@example.test" in expired
    assert outreach.get_event("claim|canary-2026|canary2@example.test|2026-12-01")["status"] == "failed"
    assert outreach.get_event("claim|canary-2026|canary2@example.test|2026-12-01")["meta"]["reason"] == "ambiguous-claim"


def test_bounce_records_suppression_and_keeps_org(test_db):
    org_id = organizations.upsert_org("nonprofit", "Bouncy", emails=["bounce@example.test"])
    suppressed, org_found = clean_bounces.suppress_bounce(
        {"campaign_slug": "nonprofits-2026"}, "bounce@example.test", "550 user unknown"
    )
    assert suppressed and org_found
    assert suppressions.is_suppressed("bounce@example.test")
    assert organizations.get_org(org_id) is not None
    doc = organizations.get_org(org_id)
    assert doc["emails"][0]["status"] == "bounced"


def test_extract_recipient_ignores_mailer_daemon():
    msg = {
        "sender_email": "Mail Delivery Subsystem <mailer-daemon@googlemail.com>",
        "subject": "Delivery Status Notification (Failure)",
        "body_text": (
            "Delivery to the following recipient failed permanently:\n\n"
            "    victim@example.test\n\n"
            "Final-Recipient: rfc822; victim@example.test\n"
        ),
    }
    assert clean_bounces.extract_bounced_address(msg["body_text"], msg["subject"]) == (
        "victim@example.test"
    )


def test_sponsor_reply_is_manual_suppression(test_db):
    suppressions.suppress(
        "sponsor@example.test",
        "manual",
        detail="sponsorship reply detected",
        source="test",
        campaign_slug="sponsors-2026",
    )
    assert suppressions.is_suppressed("sponsor@example.test")
    doc = suppressions.get_suppression("sponsor@example.test")
    assert doc["reason"] == "manual"
