"""MongoDB outreach ledger for the email monitor (PRD 26).

Replaces ``email_monitor/sheets.py``: inquiries become ``outreach`` events and
bounces become ``suppressions``.  No row is ever deleted from a sheet.
"""

from __future__ import annotations

import logging
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from sgc.normalize import normalize_email  # noqa: E402

logger = logging.getLogger(__name__)

#: .env profile → campaign slug (PRD 26 §5).
PROFILE_CAMPAIGNS = {
    "default": "nonprofits-2026",
    "volunteer": "nonprofits-2026",
    "v1d": "volunteer-2026",
    "v1m": "volunteer-2026",
    "alumn": "alumni-2026",
    "college": "college-2026",
    "university": "university-2026",
    "studentgroup": "student-groups-2026",
    "sponsor": "sponsors-2026",
    "consulting": "consulting-2026",
    "venue": "venue-2026",
}

_BOUNCED_PATTERNS = [
    re.compile(r"Final-Recipient:\s*rfc822;\s*(\S+@\S+)", re.IGNORECASE),
    re.compile(r"delivery to the following recipient.*?:\s*(\S+@\S+)", re.IGNORECASE),
    re.compile(r"could not be delivered to\s+(\S+@\S+)", re.IGNORECASE),
    re.compile(r"^To:\s*(\S+@\S+)", re.IGNORECASE | re.MULTILINE),
    re.compile(r"X-Failed-Recipients:\s*(\S+@\S+)", re.IGNORECASE),
    re.compile(r"<(\S+@\S+)>\s*\([^)]*(?:rejected|mailbox|unknown|not found|does not)", re.IGNORECASE),
    re.compile(r"(?:message|email|mail).*?(?:wasn'?t|was not|couldn'?t|could not)\s+(?:delivered|be delivered)\s+(?:to\s+)?<?(\S+@\S+)>?", re.IGNORECASE),
    re.compile(r"Address not found[\s\S]{0,200}?<(\S+@\S+)>", re.IGNORECASE),
]

_SKIP_LOCAL_PARTS = {"mailer-daemon", "postmaster", "mail-daemon", "nobody", "no-reply", "noreply"}


def _campaign_subjects() -> list[tuple[str, str]]:
    """Return ``(subject, campaign_slug)`` pairs from GMailer/.env* files."""
    gmailer = _REPO_ROOT / "GMailer"
    pairs: list[tuple[str, str]] = []
    for env_file in sorted(gmailer.glob(".env*")):
        if env_file.name.endswith(".example"):
            continue
        subject = ""
        try:
            for line in env_file.read_text(encoding="utf-8").splitlines():
                if line.strip().startswith("EMAIL_SUBJECT="):
                    subject = line.split("=", 1)[1].strip().strip("\"'")
                    break
        except OSError:
            continue
        if not subject:
            continue
        suffix = env_file.name[len(".env.") :] if env_file.name != ".env" else "default"
        pairs.append((subject, PROFILE_CAMPAIGNS.get(suffix, "unmatched")))
    return pairs


def campaign_for_subject(subject: str) -> str:
    """Match a reply subject to a campaign; never guess (returns ``unmatched``)."""
    normalized = re.sub(r"^(?:re|fwd?)\s*:\s*", "", subject or "", flags=re.IGNORECASE).strip()
    for campaign_subject, slug in _campaign_subjects():
        candidate = re.sub(r"^(?:re|fwd?)\s*:\s*", "", campaign_subject, flags=re.IGNORECASE).strip()
        if normalized.lower() == candidate.lower():
            return slug
    return "unmatched"


def extract_bounced_address(msg: dict[str, Any], classification: Optional[dict] = None) -> Optional[str]:
    """Extract the real recipient, never the mailer-daemon sender."""
    slots = (classification or {}).get("slots") or {}
    if isinstance(slots, dict):
        candidate = normalize_email(slots.get("contact_email", ""))
        if candidate:
            return candidate
    body = msg.get("body_text", "") or ""
    for pattern in _BOUNCED_PATTERNS:
        for match in pattern.finditer(body):
            candidate = normalize_email(match.group(1))
            if not candidate:
                continue
            if candidate.split("@")[0] in _SKIP_LOCAL_PARTS:
                continue
            return candidate
    return None


def _ensure_campaign(slug: str) -> str:
    from sgc.repo import campaigns

    if not campaigns.get_campaign(slug):
        campaigns.upsert_campaign(
            {
                "slug": slug,
                "name": "Unmatched email monitor inquiries" if slug == "unmatched" else slug,
                "kind": "volunteer_recruitment",
                "year": 2026,
                "status": "active",
            }
        )
    return slug


def record_inquiry(email: str, subject: str, thread_id: str) -> Optional[Any]:
    """Record an inbound inquiry as a ``replied`` outreach event (idempotent)."""
    from sgc.repo import outreach

    normalized = normalize_email(email)
    if not normalized:
        logger.warning("inquiry has no valid sender; not logged")
        return None
    campaign = _ensure_campaign(campaign_for_subject(subject))
    event_key = f"inquiry|{thread_id}|{normalized}"
    doc = {
        "event_key": event_key,
        "campaign_slug": campaign,
        "channel": "email",
        "status": "replied",
        "at": datetime.now(timezone.utc),
        "actor": "autopilot",
        "recipient": {"email": email, "email_normalized": normalized},
        "message": {"provider": "gmail_api", "thread_id": thread_id},
        "meta": {"subject": subject, "unmatched_campaign": campaign == "unmatched"},
    }
    return outreach.log_event(doc)


def _org_for_email(normalized: str):
    from sgc.db import get_db

    return get_db()["organizations"].find_one(
        {"emails.address_normalized": normalized}, {"_id": 1}
    )


def record_bounce(email: str, detail: str = "", campaign_slug: Optional[str] = None) -> bool:
    """Record a bounce as an active suppression and mark the address bounced."""
    from sgc.repo import organizations, suppressions

    normalized = normalize_email(email)
    if not normalized:
        return False
    suppressions.suppress(
        normalized,
        "hard_bounce",
        detail=(detail or "")[:500] or None,
        source="email_monitor",
        campaign_slug=campaign_slug,
    )
    org = _org_for_email(normalized)
    if org:
        organizations.set_email_status(org["_id"], normalized, "bounced", detail=detail or None)
    logger.info("recorded bounce suppression for %s (org_found=%s)", normalized, bool(org))
    return True


def record_sponsor_reply(email: str) -> bool:
    """A sponsor replied to an outreach subject: suppress further sends manually."""
    from sgc.repo import suppressions

    normalized = normalize_email(email)
    if not normalized:
        return False
    suppressions.suppress(
        normalized,
        "manual",
        detail="sponsorship reply detected",
        source="email_monitor",
        campaign_slug="sponsors-2026",
    )
    return True
