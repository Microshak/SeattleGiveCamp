"""
Gmail email poller — fetches unread messages from Gmail and sends replies.

Uses Gmail IMAP for inbox polling and SMTP for outgoing replies.
Already-processed message IDs are tracked in SQLite's response_log
table to avoid re-processing messages that have already been handled.
"""

import imaplib
import logging
import re
from email import message_from_bytes
from email.header import decode_header
from email.message import EmailMessage
from email.utils import parseaddr
from typing import Optional

from email_monitor.auth import imap_connect, smtp_connect
from email_monitor.config import settings

logger = logging.getLogger(__name__)


def get_processed_ids() -> set[str]:
    """Return the set of message IDs already processed."""
    from email_monitor.db import get_connection

    conn = get_connection()
    rows = conn.execute(
        "SELECT DISTINCT message_id FROM response_log"
    ).fetchall()
    return {row["message_id"] for row in rows}


def fetch_unread(top: int = 50) -> list[dict]:
    """Fetch unread Gmail messages from the configured inbox."""
    already_processed = get_processed_ids()

    try:
        conn = imap_connect()
    except Exception as exc:
        logger.error("IMAP connection failed: %s", exc)
        return []

    try:
        conn.select("INBOX")
        typ, data = conn.uid("search", None, "UNSEEN")
        if typ != "OK" or not data or not data[0]:
            return []

        uids = data[0].split()
        if not uids:
            return []

        uids = uids[-top:]
        messages = []

        for uid in reversed(uids):
            uid_str = uid.decode() if isinstance(uid, bytes) else str(uid)
            typ, fetch_data = conn.uid("fetch", uid_str, "(RFC822)")
            if typ != "OK" or not fetch_data or not fetch_data[0]:
                continue

            raw = fetch_data[0][1]
            if not raw:
                continue

            msg = message_from_bytes(raw)
            if uid_str in already_processed:
                logger.debug("Skipping already-processed message %s", uid_str)
                continue

            sender_name, sender_email = parseaddr(msg.get("From", ""))
            messages.append(
                {
                    "id": uid_str,
                    "conversationId": msg.get("In-Reply-To")
                    or msg.get("References")
                    or msg.get("Message-ID")
                    or uid_str,
                    "subject": _decode_header(msg.get("Subject", "")),
                    "sender_email": sender_email,
                    "sender_name": sender_name,
                    "body_text": _extract_text(msg),
                    "received": msg.get("Date", ""),
                }
            )

        return messages
    finally:
        try:
            conn.logout()
        except Exception:
            pass


def send_email(
    to_address: str,
    subject: str,
    body_html: str,
) -> bool:
    """Send an email through Gmail SMTP using the configured account."""
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = settings.gmail_email
    msg["To"] = to_address
    msg.set_content("This email requires an HTML-compatible email client.")
    msg.add_alternative(body_html, subtype="html")

    try:
        with smtp_connect() as smtp:
            smtp.send_message(msg)
        logger.info("Email sent to %s — subject: %s", to_address, subject)
        return True
    except Exception as exc:
        logger.error("SMTP send failed: %s", exc)
        return False


def _decode_header(value: Optional[str]) -> str:
    if not value:
        return ""

    parts = decode_header(value)
    decoded_parts = []
    for part, encoding in parts:
        if isinstance(part, bytes):
            decoded_parts.append(
                part.decode(encoding or "utf-8", errors="replace")
            )
        else:
            decoded_parts.append(part)
    return "".join(decoded_parts)


def _extract_text(msg) -> str:
    """Extract plain text from an email.message.Message object.

    Handles multipart emails, HTML-only emails, and decodes HTML entities.
    Always returns clean plain text suitable for the LLM classifier.
    """
    import html as _html

    if msg.is_multipart():
        # Prefer text/plain part
        for part in msg.walk():
            content_type = part.get_content_type()
            disposition = part.get_content_disposition()
            if content_type == "text/plain" and disposition != "attachment":
                payload = part.get_payload(decode=True)
                if payload:
                    return payload.decode(
                        part.get_content_charset() or "utf-8",
                        errors="replace",
                    ).strip()
        # Fall back to text/html
        for part in msg.walk():
            content_type = part.get_content_type()
            disposition = part.get_content_disposition()
            if content_type == "text/html" and disposition != "attachment":
                payload = part.get_payload(decode=True)
                if payload:
                    html = payload.decode(
                        part.get_content_charset() or "utf-8",
                        errors="replace",
                    )
                    return _strip_html(html)
        return ""

    # Single-part message
    payload = msg.get_payload(decode=True)
    if not payload:
        return ""

    raw = payload.decode(
        msg.get_content_charset() or "utf-8",
        errors="replace",
    )

    # If it's HTML (or looks like HTML), strip tags and decode entities
    content_type = msg.get_content_type()
    if content_type == "text/html" or _looks_like_html(raw):
        return _strip_html(raw)

    return raw.strip()


def delete_email(uid: str) -> bool:
    """Delete an email from Gmail by its IMAP UID.

    Marks the message as deleted (\\Deleted flag) and expunges immediately.
    Returns True on success, False on failure.
    """
    try:
        conn = imap_connect()
    except Exception as exc:
        logger.error("IMAP connection failed for delete: %s", exc)
        return False

    try:
        conn.select("INBOX")
        uid_bytes = uid.encode() if isinstance(uid, str) else uid
        typ, data = conn.uid("store", uid_bytes, "+FLAGS", "\\Deleted")
        if typ != "OK":
            logger.warning("Failed to mark email %s as deleted: %s", uid, data)
            return False
        conn.expunge()
        logger.info("Deleted email %s from Gmail", uid)
        return True
    except Exception as exc:
        logger.error("Failed to delete email %s: %s", uid, exc)
        return False
    finally:
        try:
            conn.logout()
        except Exception:
            pass


def move_to_spam(uid: str) -> bool:
    """Move an email from INBOX to a SPAM folder in Gmail.

    Creates the SPAM folder if it doesn't exist, copies the message there,
    then deletes it from INBOX. Returns True on success.
    """
    try:
        conn = imap_connect()
    except Exception as exc:
        logger.error("IMAP connection failed for spam move: %s", exc)
        return False

    try:
        conn.select("INBOX")
        uid_bytes = uid.encode() if isinstance(uid, str) else uid

        # Create SPAM folder if it doesn't exist
        typ, data = conn.list()
        spam_exists = any(b"SPAM" in (d or b"") for d in (data or []))
        if not spam_exists:
            conn.create("SPAM")
            logger.info("Created SPAM folder in Gmail")

        # Copy the message to SPAM folder
        typ, data = conn.uid("copy", uid_bytes, "SPAM")
        if typ != "OK":
            logger.warning("Failed to copy email %s to SPAM: %s", uid, data)
            return False

        # Mark as deleted in INBOX and expunge
        conn.uid("store", uid_bytes, "+FLAGS", "\\Deleted")
        conn.expunge()
        logger.info("Moved email %s to SPAM folder", uid)
        return True
    except Exception as exc:
        logger.error("Failed to move email %s to SPAM: %s", uid, exc)
        return False
    finally:
        try:
            conn.logout()
        except Exception:
            pass


def _looks_like_html(text: str) -> bool:
    """Quick heuristic to detect if text contains HTML."""
    sample = text[:2000].strip().lower()
    return bool(re.search(r"<(html|body|div|p|br|table|head|meta)\b", sample))


def _strip_html(html: str) -> str:
    """Strip HTML tags and decode HTML entities, returning clean plain text."""
    import html as _html

    # Decode HTML entities — loop to handle double-encoding (e.g., &amp;mdash;)
    text = html
    for _ in range(3):  # up to 3 levels of entity nesting
        decoded = _html.unescape(text)
        if decoded == text:
            break
        text = decoded

    # Remove <style> and <script> blocks entirely
    text = re.sub(r"<style[^>]*>.*?</style>", " ", text, flags=re.DOTALL | re.IGNORECASE)
    text = re.sub(r"<script[^>]*>.*?</script>", " ", text, flags=re.DOTALL | re.IGNORECASE)

    # Replace block-level tags with newlines for readability
    text = re.sub(r"</?(?:div|p|br|h\d|li|tr|table|hr|blockquote|section|article|header|footer)[^>]*>", "\n", text, flags=re.IGNORECASE)

    # Strip all remaining HTML tags
    text = re.sub(r"<[^>]+>", " ", text)

    # Collapse whitespace
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = re.sub(r" *\n *", "\n", text)

    return text.strip()
