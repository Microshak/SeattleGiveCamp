"""
Bounce handler — when a bounce email is detected, match it to the campaign
that sent it and record a MongoDB suppression (never delete a prospect row).
"""

import logging
import os
import re
from pathlib import Path
from typing import Optional

from email_monitor import ledger
from email_monitor.config import settings

logger = logging.getLogger(__name__)

# Common patterns to extract the bounced recipient from a bounce body
_BOUNCED_EMAIL_PATTERNS = [
    # RFC 3464 DSN format
    re.compile(r"Final-Recipient:\s*rfc822;\s*(\S+@\S+)", re.IGNORECASE),
    # Mailer-daemon / common bounce messages
    re.compile(r"delivery to the following recipient.*?:\s*(\S+@\S+)", re.IGNORECASE),
    re.compile(r"could not be delivered to\s+(\S+@\S+)", re.IGNORECASE),
    # Original To: header quoted in bounce
    re.compile(r"^To:\s*(\S+@\S+)", re.IGNORECASE | re.MULTILINE),
    # Generic "address not found" style
    re.compile(r"The following (?:recipient|address|email|e-mail)[^\n]*?failed[^\n]*?:\s*(\S+@\S+)", re.IGNORECASE),
    # Mailbox full / user unknown
    re.compile(r"<(\S+@\S+)>\s*\([^)]*(?:rejected|mailbox|unknown|does not|not found|User unknown)", re.IGNORECASE),
    # Any email in angle brackets near error messages
    re.compile(r"(?:failed|rejected|bounce|error|undeliverable)[^<]*<(\S+@\S+)>", re.IGNORECASE),
]


def _parse_env_file(filepath: Path) -> Optional[dict]:
    """Parse a .env.* file and return {subject, campaign_slug} or None."""
    try:
        with open(filepath, "r") as f:
            content = f.read()
    except Exception:
        return None

    result = {}
    for line in content.split("\n"):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        # Handle KEY="value" or KEY=value format
        match = re.match(r'^(\w+)=["\']?(.*?)["\']?\s*$', line)
        if not match:
            continue
        key, value = match.group(1), match.group(2)

        if key == "EMAIL_SUBJECT":
            result["subject"] = value

    if "subject" not in result:
        return None
    suffix = filepath.name[len(".env.") :] if filepath.name != ".env" else "default"
    result["campaign_slug"] = ledger.PROFILE_CAMPAIGNS.get(suffix, "unmatched")
    return result


def _load_all_campaigns() -> list[dict]:
    """Scan all .env.* files in the GMailer directory and return campaign configs."""
    gmailer_dir = Path(settings.gmailer_dir)
    campaigns = []

    for env_file in sorted(gmailer_dir.glob(".env.*")):
        campaign = _parse_env_file(env_file)
        if campaign:
            campaign["_file"] = env_file.name
            campaigns.append(campaign)
            logger.debug("Loaded campaign '%s' from %s", campaign["subject"][:40], env_file.name)

    logger.info("Loaded %d campaign config(s) from %s", len(campaigns), gmailer_dir)
    return campaigns


def _extract_bounced_address(email_data: dict, classification: dict) -> Optional[str]:
    """
    Extract the actual bounced email address from the classification slots
    or by parsing the bounce body.
    """
    # 1. Try classification slots first
    slots = classification.get("slots", {})
    if isinstance(slots, dict):
        contact_email = slots.get("contact_email", "").strip()
        if contact_email and "@" in contact_email:
            return contact_email

    # 2. Parse the bounce body
    body = email_data.get("body_text", "")
    if not body:
        return None

    for pattern in _BOUNCED_EMAIL_PATTERNS:
        match = pattern.search(body)
        if match:
            addr = match.group(1).strip().lower()
            # Skip the sender email (postmaster, mailer-daemon, etc.)
            if addr and "@" in addr:
                # Filter out common bounce sender addresses
                skip_domains = {"mailer-daemon", "postmaster", "mail-daemon"}
                local_part = addr.split("@")[0].lower()
                if local_part not in skip_domains:
                    logger.info("Extracted bounced address from body: %s", addr)
                    return addr

    return None


def _find_matching_campaign(bounce_body: str, campaigns: list[dict]) -> Optional[dict]:
    """
    Search the bounce body for each campaign's email subject to find
    which campaign the bounce belongs to.

    Gmail bounce bodies typically wrap the original message as:
      - Inline quoted text with headers like "Subject: ..."
      - A forwarded message section
      - Encoded MIME headers
    """
    bounce_lower = bounce_body.lower()

    # Normalize the body for matching
    body_normalized = re.sub(r"\s+", " ", bounce_lower).strip()

    # Strategy 1: Look for "Subject: <campaign subject>" in the body
    # Gmail bounces often include the original headers inline
    for campaign in campaigns:
        subject = campaign["subject"]
        subject_normalized = re.sub(r"\s+", " ", subject).strip().lower()

        # Check if the full normalized subject appears anywhere in the body
        if subject_normalized in body_normalized:
            logger.info("Matched bounce to campaign '%s' (%s)", subject[:50], campaign.get("_file", "?"))
            return campaign

        # Also check for "Subject: ..." pattern
        if f"subject: {subject_normalized}" in body_normalized:
            logger.info("Matched bounce via Subject: header to '%s' (%s)", subject[:50], campaign.get("_file", "?"))
            return campaign

    # Strategy 2: Try matching significant keywords from each subject (3+ words > 3 chars)
    best_match = None
    best_score = 0
    for campaign in campaigns:
        subject = campaign["subject"]
        # Get distinct significant words (> 3 chars, not stop words)
        stop_words = {"the", "for", "and", "from", "with", "your", "this", "that", "have", "will"}
        words = [w for w in subject.lower().split() if len(w) > 3 and w not in stop_words]
        if len(words) >= 2:
            matches = sum(1 for w in words if w in bounce_lower)
            score = matches / len(words)
            if score >= 0.5 and score > best_score:
                best_score = score
                best_match = campaign

    if best_match and best_score >= 0.5:
        logger.info("Keyword-matched bounce to campaign '%s' (score=%.0f%%, file=%s)",
                   best_match["subject"][:50], best_score * 100, best_match.get("_file", "?"))
        return best_match

    # Strategy 3: Try matching just the first significant portion of the subject
    # (in case Gmail truncates or encodes it)
    for campaign in campaigns:
        subject = campaign["subject"]
        # Take first 40 chars after stripping common prefixes
        short = re.sub(r"^\s*(?:re|fwd?)\s*:\s*", "", subject, flags=re.IGNORECASE).strip()[:40].lower()
        if len(short) > 20 and short in body_normalized:
            logger.info("Prefix-matched bounce to campaign '%s' (%s)", subject[:50], campaign.get("_file", "?"))
            return campaign

    logger.warning("Could not match bounce to any campaign (tried %d campaigns)", len(campaigns))
    # Debug: log the subject lines we searched for
    for c in campaigns:
        logger.debug("  Campaign subject: %s", c["subject"][:60])
    return None


def handle_bounce_suppression(email_data: dict, classification: dict) -> bool:
    """Extract the bounced recipient, match the campaign and record a suppression.

    Returns True when a suppression was written.  The source row/document is
    never deleted; the address simply becomes unselectable.
    """
    bounced_addr = _extract_bounced_address(email_data, classification)
    if not bounced_addr:
        logger.warning(
            "Could not extract bounced email address from bounce message %s",
            email_data.get("id", "?")[:12],
        )
        return False

    logger.info("Bounced address identified: %s", bounced_addr)
    campaigns = _load_all_campaigns()
    campaign = _find_matching_campaign(email_data.get("body_text", ""), campaigns)
    campaign_slug = campaign.get("campaign_slug") if campaign else None
    if campaign is None:
        logger.warning("Could not match bounce to any campaign; recording unmatched suppression")
    return ledger.record_bounce(
        bounced_addr, detail=email_data.get("body_text", "")[:500], campaign_slug=campaign_slug
    )


# Backwards-compatible name used by older callers.
handle_bounce_sheet_removal = handle_bounce_suppression
