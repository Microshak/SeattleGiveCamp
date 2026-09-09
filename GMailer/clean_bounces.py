#!/usr/bin/env python3
"""
Gmail Bounce Cleaner — finds Delivery Status Notification (Failure) emails
in Gmail inbox, deletes them, and removes the bounced addresses from the
associated Google Sheet (Nonprofits tab).

Usage:
    python clean_bounces.py              # use default .env.sponsor
    python clean_bounces.py sponsor      # same as above
    python clean_bounces.py --dry-run    # preview only, no deletion

Configuration is read from .env.<profile> (defaults to .env.sponsor).
"""

import argparse
import imaplib
import logging
import os
import re
import sys
from datetime import datetime, timedelta
from email import message_from_bytes
from email.header import decode_header
from email.utils import parseaddr, parsedate_to_datetime
from pathlib import Path
from typing import Optional

import gspread
from dotenv import load_dotenv

# ── Logging ─────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("clean_bounces")

# ── Regex patterns to extract the bounced recipient from bounce body ────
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
    # Mailbox full / user unknown / address not found
    re.compile(r"<(\S+@\S+)>\s*\([^)]*(?:rejected|mailbox|unknown|does not|not found|User unknown|mailbox full)", re.IGNORECASE),
    # Any email in angle brackets near error messages
    re.compile(r"(?:failed|rejected|bounce|error|undeliverable)[^<]*<(\S+@\S+)>", re.IGNORECASE),
    # "550 5.1.1 ... <email>" SMTP error format
    re.compile(r"5(?:50|51|52|53|54)\s[\d.]+\s.*?<(\S+@\S+)>", re.IGNORECASE),
    # Generic angle-bracket email near "The following address"
    re.compile(r"address[^<]*<(\S+@\S+)>", re.IGNORECASE),
    # Gmail-specific: "The address <email> couldn't be found"
    re.compile(r"(?:address|recipient|email)\s+(?:<(\S+@\S+)>|(\S+@\S+))\s+(?:couldn'?t|wasn'?t|could not|was not|doesn'?t|does not)", re.IGNORECASE),
    # Gmail DSN: "X-Failed-Recipients: email"
    re.compile(r"X-Failed-Recipients:\s*(\S+@\S+)", re.IGNORECASE),
    # "Message was not delivered to <email>"
    re.compile(r"(?:not delivered|undeliverable)[^<\n]*<(\S+@\S+)>", re.IGNORECASE),
    # Gmail SMTP error with angle brackets anywhere in error line
    re.compile(r"<(\S+@\S+)>\s*[:;,]?\s*(?:.*?(?:550|551|552|553|554|5\.\d\.\d|Host unknown|Unrouteable))", re.IGNORECASE),
    # Generic: any quoted email after "Original-Recipient:"
    re.compile(r"Original-Recipient:\s*rfc822;\s*(\S+@\S+)", re.IGNORECASE),
    # Gmail "Address not found" format: "Your message wasn't delivered to <email>"
    re.compile(r"(?:message|email|mail).*?(?:wasn'?t|was not|couldn'?t|could not)\s+(?:delivered|be delivered)\s+(?:to\s+)?<?(\S+@\S+)>?", re.IGNORECASE),
    # Gmail bold error: "** Address not found **" followed by email nearby
    re.compile(r"\*{1,3}\s*Address not found\s*\*{1,3}[\s\S]{0,200}?<(\S+@\S+)>", re.IGNORECASE),
    # Gmail "Address not found" in plain text near email
    re.compile(r"Address not found[\s\S]{0,100}?<(\S+@\S+)>", re.IGNORECASE),
    # "The response was: ... 550 ... <email>"
    re.compile(r"The response was:[\s\S]{0,150}?<(\S+@\S+)>", re.IGNORECASE),
]

# Subjects that indicate a bounce/failure notification
_BOUNCE_SUBJECTS = [
    "Delivery Status Notification (Failure)",
    "Undelivered Mail Returned to Sender",
    "Mail delivery failed",
    "Returned mail",
    "Mail System Error - Returned Mail",
    "failure notice",
    "Undeliverable",
    "Postmaster notify",
]


def load_config(profile: str) -> Optional[dict]:
    """Load configuration from .env.<profile> file. Returns None on failure."""
    env_file = Path(__file__).parent / f".env.{profile}"
    if not env_file.exists():
        logger.error("Config file not found: %s", env_file)
        return None

    load_dotenv(env_file, override=True)

    config = {
        "gmail_email": os.getenv("SENDER_EMAIL", ""),
        "gmail_app_password": os.getenv("SENDER_PASSWORD", ""),
        "sheet_url": os.getenv("GOOGLE_SHEET_URL", ""),
        "sheet_name": os.getenv("GOOGLE_SHEET_NAME", "Nonprofits"),
        "service_account_file": os.getenv("SERVICE_ACCOUNT_FILE", ""),
        "profile": profile,
    }

    # Resolve relative service account path
    sa_file = config["service_account_file"]
    if sa_file.startswith("./"):
        config["service_account_file"] = str(Path(__file__).parent / sa_file[2:])

    if not config["gmail_email"] or not config["gmail_app_password"]:
        logger.error("SENDER_EMAIL and SENDER_PASSWORD must be set in %s", env_file)
        return None

    if not config["sheet_url"]:
        logger.error("GOOGLE_SHEET_URL must be set in %s", env_file)
        return None

    logger.info("Loaded config from %s — sheet: %s / %s",
                env_file.name, config["sheet_name"], config["sheet_url"][:50])
    return config


def imap_connect(config: dict) -> imaplib.IMAP4_SSL:
    """Connect and authenticate to Gmail IMAP."""
    conn = imaplib.IMAP4_SSL("imap.gmail.com", 993)
    conn.login(config["gmail_email"], config["gmail_app_password"])
    return conn


def decode_mime_header(value: Optional[str]) -> str:
    """Decode a MIME-encoded header value."""
    if not value:
        return ""
    parts = decode_header(value)
    decoded = []
    for part, encoding in parts:
        if isinstance(part, bytes):
            decoded.append(part.decode(encoding or "utf-8", errors="replace"))
        else:
            decoded.append(part)
    return "".join(decoded)


def extract_text(msg, depth: int = 0) -> str:
    """Extract plain text from an email.message.Message (handles multipart
    and nested message/rfc822 parts that Gmail DSN bounces use)."""
    import html as _html_mod

    if depth > 3:
        return ""

    if msg.is_multipart():
        # Prefer text/plain
        for part in msg.walk():
            ct = part.get_content_type()
            disp = part.get_content_disposition()
            if ct == "text/plain" and disp != "attachment":
                payload = part.get_payload(decode=True)
                if payload:
                    return payload.decode(
                        part.get_content_charset() or "utf-8", errors="replace"
                    ).strip()
        # Fallback to text/html
        for part in msg.walk():
            ct = part.get_content_type()
            disp = part.get_content_disposition()
            if ct == "text/html" and disp != "attachment":
                payload = part.get_payload(decode=True)
                if payload:
                    raw = payload.decode(
                        part.get_content_charset() or "utf-8", errors="replace"
                    )
                    return _strip_html(raw)
        # Also look inside message/rfc822 (original message in bounce)
        for part in msg.walk():
            ct = part.get_content_type()
            if ct == "message/rfc822":
                payload = part.get_payload(decode=True)
                if payload:
                    inner_msg = message_from_bytes(payload)
                    inner_text = extract_text(inner_msg, depth + 1)
                    if inner_text:
                        return inner_text
        return ""

    # Single-part
    ct = msg.get_content_type()
    if ct == "message/rfc822":
        payload = msg.get_payload(decode=True)
        if payload:
            inner_msg = message_from_bytes(payload)
            return extract_text(inner_msg, depth + 1)

    payload = msg.get_payload(decode=True)
    if not payload:
        return ""
    raw = payload.decode(msg.get_content_charset() or "utf-8", errors="replace")
    if ct == "text/html" or _looks_like_html(raw):
        return _strip_html(raw)
    return raw.strip()


def _looks_like_html(text: str) -> bool:
    """Heuristic: does this text look like HTML?"""
    return bool(re.search(r"<\s*(html|body|div|p|br|a|table)\b", text, re.IGNORECASE))


def _strip_html(html_text: str) -> str:
    """Strip HTML tags and decode entities, returning plain text."""
    import html as _html_mod

    # Remove scripts/styles
    text = re.sub(r"<(script|style)[^>]*>.*?</\1>", "", html_text, flags=re.DOTALL | re.IGNORECASE)
    # Replace <br> and block elements with newlines
    text = re.sub(r"<(br|p|div|tr|li)[^>]*>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"</(p|div|tr|li)>", "\n", text, flags=re.IGNORECASE)
    # Remove all other tags
    text = re.sub(r"<[^>]+>", "", text)
    # Decode HTML entities
    text = _html_mod.unescape(text)
    # Collapse whitespace
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def is_bounce_email(subject: str, sender: str, body: str = "") -> bool:
    """Check if an email is a bounce/failure notification."""
    subject_lower = subject.lower()
    body_lower = body.lower() if body else ""

    # Check known bounce subjects
    for bs in _BOUNCE_SUBJECTS:
        if bs.lower() in subject_lower:
            return True

    # Check sender: mailer-daemon, postmaster, etc.
    sender_lower = sender.lower()
    bounce_senders = [
        "mailer-daemon", "postmaster", "mail-daemon",
        "mail delivery system", "mail delivery subsystem",
    ]
    for bs in bounce_senders:
        if bs in sender_lower:
            return True

    # Check for common bounce subject patterns
    bounce_subject_patterns = [
        r"delivery.*(?:fail|status|notification|delay)",
        r"(?:undeliver|return|bounce|reject).*(?:mail|message)",
        r"mail.*(?:fail|error|return|undeliver)",
        r"failure.*(?:notice|notification|delivery)",
    ]
    for pat in bounce_subject_patterns:
        if re.search(pat, subject_lower):
            return True

    # Check body for bounce indicators (catches "Address not found" etc.)
    bounce_body_indicators = [
        "address not found",
        "your message wasn't delivered",
        "message not delivered",
        "delivery has failed",
        "message was rejected",
        "recipient was not found",
        "user unknown",
        "mailbox not found",
        "does not exist",
        "unrouteable address",
        "550 5.1.1",         # SMTP code for recipient rejected
        "550 5.1.10",        # SMTP code for recipient not found
        "550 5.4.1",         # Relay access denied
    ]
    for indicator in bounce_body_indicators:
        if indicator in body_lower:
            return True

    return False


def _clean_extracted_address(addr: str) -> Optional[str]:
    """Clean up an extracted email address: strip mailto:, angle brackets, etc."""
    if not addr:
        return None
    addr = addr.strip()
    # Remove mailto: prefix
    if addr.lower().startswith("mailto:"):
        addr = addr[7:]
    # Remove angle brackets
    addr = addr.strip("<>")
    # Remove trailing punctuation
    addr = addr.rstrip(".,;:'\"")
    addr = addr.strip()
    if "@" not in addr:
        return None
    return addr.lower()


def extract_bounced_address(body: str, subject: str) -> Optional[str]:
    """Extract the bounced email address from the bounce body."""
    if not body:
        return None

    skip_domains = {"mailer-daemon", "postmaster", "mail-daemon", "nobody"}

    # Try structured patterns first
    for pattern in _BOUNCED_EMAIL_PATTERNS:
        match = pattern.search(body)
        if match:
            # Some patterns have two capture groups; try group(1) then group(2)
            addr = match.group(1) or match.group(2)
            cleaned = _clean_extracted_address(addr)
            if cleaned:
                local_part = cleaned.split("@")[0]
                if local_part not in skip_domains:
                    return cleaned

    # Last resort: find any email in angle brackets in first 3000 chars
    # that isn't the sender's own email
    for m in re.finditer(r"<([^>]+@[^>]+)>", body[:3000]):
        addr = m.group(1).strip()
        cleaned = _clean_extracted_address(addr)
        if cleaned:
            local = cleaned.split("@")[0]
            if local not in skip_domains and local not in ("yourname",):
                return cleaned

    return None


def find_bounce_emails(config: dict, days_back: int = 30) -> list[dict]:
    """Search Gmail inbox for bounce/failure notification emails.
    Only searches messages from the last *days_back* days.
    Returns list of dicts with id, subject, sender, body, bounced_address.
    """
    logger.info("Connecting to Gmail IMAP...")
    conn = imap_connect(config)
    bounces = []

    try:
        conn.select("INBOX")

        # Build date string for IMAP SINCE (DD-Mon-YYYY format)
        since_date = (datetime.now() - timedelta(days=days_back)).strftime("%d-%b-%Y")

        # Search with multiple criteria for bounce emails + date restriction
        # Gmail IMAP search supports OR (parenthesized) and SINCE
        search_criteria = (
            'OR OR OR OR OR OR OR '
            'SUBJECT "Delivery Status Notification (Failure)" '
            'SUBJECT "Undelivered Mail Returned to Sender" '
            'SUBJECT "Mail delivery failed" '
            'SUBJECT "Returned mail" '
            'SUBJECT "failure notice" '
            'SUBJECT "Undeliverable" '
            'SUBJECT "Mail System Error" '
            'TEXT "Address not found"'
        )

        logger.info("Searching inbox for bounce emails since %s (last %d days)...",
                    since_date, days_back)
        typ, data = conn.uid("search", None, f"({search_criteria}) SINCE {since_date}")
        if typ != "OK":
            logger.error("IMAP search failed: %s", data)
            return []

        uids = data[0].split()
        if not uids:
            logger.info("No bounce emails found in the last %d days.", days_back)
            return []

        logger.info("Found %d candidate bounce emails. Fetching details...", len(uids))

        for uid_bytes in uids:
            uid = uid_bytes.decode() if isinstance(uid_bytes, bytes) else str(uid_bytes)
            typ, fetch_data = conn.uid("fetch", uid, "(RFC822)")
            if typ != "OK" or not fetch_data or not fetch_data[0]:
                continue

            raw = fetch_data[0][1]
            if not raw:
                continue

            msg = message_from_bytes(raw)
            subject = decode_mime_header(msg.get("Subject", ""))
            sender_name, sender_email = parseaddr(msg.get("From", ""))
            body = extract_text(msg)

            # Double-check it's actually a bounce (checks subject, sender, and body)
            if not is_bounce_email(subject, sender_email, body):
                logger.debug("Skipping non-bounce: %s from %s", subject[:60], sender_email)
                continue

            bounced_addr = extract_bounced_address(body, subject)

            bounces.append({
                "uid": uid,
                "subject": subject,
                "sender": sender_email,
                "body": body,
                "bounced_address": bounced_addr,
            })

            logger.info("  Bounce #%s: %s → bounced: %s",
                        uid, subject[:70], bounced_addr or "(could not extract)")

    finally:
        try:
            conn.logout()
        except Exception:
            pass

    logger.info("Found %d confirmed bounce emails.", len(bounces))
    return bounces


def delete_email_from_gmail(config: dict, uid: str) -> bool:
    """Delete a single email from Gmail by UID."""
    conn = imap_connect(config)
    try:
        conn.select("INBOX")
        uid_bytes = uid.encode() if isinstance(uid, str) else uid
        typ, data = conn.uid("store", uid_bytes, "+FLAGS", "\\Deleted")
        if typ != "OK":
            logger.warning("Failed to mark email %s as deleted: %s", uid, data)
            return False
        conn.expunge()
        logger.info("  ✓ Deleted email %s from Gmail", uid)
        return True
    except Exception as exc:
        logger.error("Failed to delete email %s: %s", uid, exc)
        return False
    finally:
        try:
            conn.logout()
        except Exception:
            pass


def remove_from_sheet(config: dict, email: str) -> bool:
    """Remove the row with matching email from the Google Sheet."""
    if not email:
        return False

    email_lower = email.strip().lower()
    sa_file = config["service_account_file"]

    if not sa_file or not os.path.isfile(sa_file):
        logger.error("Service account file not found: %s", sa_file)
        return False

    try:
        gc = gspread.service_account(filename=sa_file)
        sh = gc.open_by_url(config["sheet_url"])
        ws = sh.worksheet(config["sheet_name"])
    except Exception as exc:
        logger.error("Google Sheets connection error: %s", exc)
        return False

    try:
        all_values = ws.get_all_values()
    except Exception as exc:
        logger.error("Failed to read sheet: %s", exc)
        return False

    if len(all_values) < 2:
        logger.info("Sheet '%s' has no data rows.", config["sheet_name"])
        return False

    header = all_values[0]
    try:
        email_col_idx = header.index("Email")
    except ValueError:
        logger.error("No 'Email' column found in sheet '%s'.", config["sheet_name"])
        logger.info("Available columns: %s", header)
        return False

    # Find matching row (1-based, row 1 = header)
    for i, row in enumerate(all_values[1:], start=2):
        cell_email = row[email_col_idx].strip().lower() if len(row) > email_col_idx else ""
        if cell_email == email_lower:
            logger.info("  ✓ Removing row %d from '%s': %s", i, config["sheet_name"], email)
            ws.delete_rows(i)
            return True

    logger.info("  ℹ Email '%s' not found in '%s' (may already be removed).", email, config["sheet_name"])
    return False


def discover_profiles() -> list[str]:
    """Return profile names found as .env.<profile> files, sorted."""
    env_dir = Path(__file__).parent
    profiles = []
    for env_file in sorted(env_dir.glob(".env.*")):
        suffix = env_file.name[len(".env."):]
        if suffix:
            profiles.append(suffix)
    return profiles


def run_profile(profile: str, args) -> Optional[dict]:
    """Run the bounce cleaner for one profile. Returns summary counts or None."""
    config = load_config(profile)
    if config is None:
        return None

    print("\n" + "-" * 60)
    print(f"  Profile:    {profile}")
    print(f"  Gmail:      {config['gmail_email']}")
    print(f"  Sheet:      {config['sheet_name']}")
    print(f"  Date range: Last {args.days} days")
    if args.dry_run:
        print(f"  Mode:       DRY RUN (no changes will be made)")
    print("-" * 60)

    try:
        # Step 1: Find all bounce emails
        bounces = find_bounce_emails(config, days_back=args.days)

        if not bounces:
            print("  ✓ No bounce emails to clean for this profile.\n")
            return {"found": 0, "deleted": 0, "removed": 0, "failed": 0}

        # Step 2: Process each bounce
        deleted_count = 0
        sheet_removed_count = 0
        failed_extractions = 0

        for i, bounce in enumerate(bounces):
            if args.max_delete > 0 and deleted_count >= args.max_delete:
                logger.info("Reached max-delete limit of %d. Stopping.", args.max_delete)
                break

            print(f"\n--- Bounce {i+1}/{len(bounces)} ---")
            print(f"  Subject: {bounce['subject'][:100]}")
            print(f"  From:    {bounce['sender']}")

            if bounce["bounced_address"]:
                print(f"  Bounced: {bounce['bounced_address']}")
            else:
                print(f"  Bounced: (could not extract — will still delete email)")
                failed_extractions += 1

            if args.dry_run:
                print("  [DRY RUN] Would delete email and remove from sheet.")
                deleted_count += 1
                if bounce["bounced_address"]:
                    sheet_removed_count += 1
            else:
                # Delete from Gmail
                if delete_email_from_gmail(config, bounce["uid"]):
                    deleted_count += 1

                # Remove from Google Sheet
                if bounce["bounced_address"]:
                    if remove_from_sheet(config, bounce["bounced_address"]):
                        sheet_removed_count += 1

        return {"found": len(bounces), "deleted": deleted_count,
                "removed": sheet_removed_count, "failed": failed_extractions}

    except Exception as exc:
        logger.error("Profile %s failed — skipping: %s", profile, exc)
        return None


def main():
    parser = argparse.ArgumentParser(
        description="Clean bounce emails from Gmail and remove bounced addresses from Google Sheet."
    )
    parser.add_argument(
        "profile", nargs="?", default=None,
        help="Profile name for .env.<profile> file. Omit to run ALL profiles."
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Preview only — do not delete emails or modify sheet"
    )
    parser.add_argument(
        "--max-delete", type=int, default=0,
        help="Maximum number of bounces to process per profile (0 = unlimited)"
    )
    parser.add_argument(
        "--days", type=int, default=30,
        help="Only process bounces from the last N days (default: 30)"
    )
    args = parser.parse_args()

    # Decide which profiles to run
    if args.profile:
        profiles = [args.profile]
    else:
        profiles = discover_profiles()
        if not profiles:
            logger.error("No .env.<profile> files found in %s", Path(__file__).parent)
            sys.exit(1)

    print("\n" + "=" * 60)
    print("  Gmail Bounce Cleaner")
    print("=" * 60)
    print(f"  Profiles:   {', '.join(profiles)}")
    print(f"  Date range: Last {args.days} days")
    if args.dry_run:
        print(f"  Mode:       DRY RUN (no changes will be made)")
    print("=" * 60 + "\n")

    totals = {"found": 0, "deleted": 0, "removed": 0, "failed": 0}
    failed_profiles = []
    for profile in profiles:
        result = run_profile(profile, args)
        if result is None:
            failed_profiles.append(profile)
            continue
        for key in totals:
            totals[key] += result[key]

    # Summary
    print("\n" + "=" * 60)
    print("  Summary")
    print("=" * 60)
    print(f"  Profiles processed:      {len(profiles) - len(failed_profiles)}/{len(profiles)}")
    print(f"  Total bounces found:     {totals['found']}")
    print(f"  Emails deleted:          {totals['deleted']}")
    print(f"  Sheet rows removed:      {totals['removed']}")
    print(f"  Could not extract addr:  {totals['failed']}")
    if failed_profiles:
        print(f"  Failed profiles:         {', '.join(failed_profiles)}")
    if args.dry_run:
        print(f"  (DRY RUN — no actual changes made)")
    print("=" * 60)


if __name__ == "__main__":
    main()
