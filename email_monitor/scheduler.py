"""
Scheduler — runs the full email processing pipeline on an interval.

Uses APScheduler to trigger the poll → classify → route → respond pipeline
at the configured interval (default: 60 minutes).
"""

import json
import logging

from apscheduler.schedulers.background import BackgroundScheduler

from email_monitor.auth import validate_gmail_credentials
from email_monitor.classifier import PhiClassifier
from email_monitor.config import settings
from email_monitor.db import close_db, get_connection
from email_monitor.kb import KnowledgeBaseManager
from email_monitor.poller import fetch_unread, move_to_spam
from email_monitor.router import route
from email_monitor.sheets import delete_nonprofit_row_by_email


# ── Bounce sender patterns (auto-classified as bounce, no LLM needed) ──
_BOUNCE_SENDERS = [
    "mailer-daemon@googlemail.com",
    "mailer-daemon@",
    "postmaster@",
    "mail-daemon@",
]

_BOUNCE_SUBJECTS = [
    "delivery status notification",
    "mail delivery failed",
    "undeliverable",
    "returned mail",
    "mail delivery subsystem",
    "address not found",
    "delivery failure",
    "message could not be delivered",
]


def _is_bounce(msg: dict) -> bool:
    """Return True if the email is definitely a bounce-back (no LLM needed)."""
    sender = msg.get("sender_email", "").lower()
    subject = msg.get("subject", "").lower()

    for pattern in _BOUNCE_SENDERS:
        if pattern in sender:
            return True

    for pattern in _BOUNCE_SUBJECTS:
        if pattern in subject:
            return True

    return False

logger = logging.getLogger(__name__)


# ── Safe senders (never spam-filtered) ──────────────────────────────────
_SAFE_SENDERS = [
    "your-email@gmail.com",
    "@seattlegivecamp.org",
]


def _is_safe(sender_email: str) -> bool:
    """Return True if the sender should never be spam-filtered."""
    sender_lower = sender_email.lower().strip()
    for pattern in _SAFE_SENDERS:
        if pattern in sender_lower:
            return True
    return False


# ── Spam / irrelevant sender patterns (silently deleted) ───────────────
# These are commercial alerts, social media digests, and other automated
# emails that are never relevant to Seattle GiveCamp.
_SPAM_SENDER_PATTERNS = [
    # Nextdoor
    "no-reply@rs.email.nextdoor.com",
    "no-reply@is.email.nextdoor.com",
    "reply@ss.email.nextdoor.com",
    # Indeed job alerts
    "donotreply@jobalert.indeed.com",
    "donotreply@match.indeed.com",
    "alert@indeed.com",
    # Instacart
    "no-reply@customers.instacartemail.com",
    "no-reply@instacart.com",
    # RecRoom gaming
    "support@recroom.com",
    # Social / marketing
    "close_friend_updates@facebookmail.com",
    "no-reply@n.dribbble.com",
    "email@news.temuemail.com",
    "hello@news.hims.com",
    "uber@uber.com",
    "voice-noreply@google.com",
    # Newsletters
    "DailyBriefing@reply.usatoday.com",
    "subscriptions@message.bloomberg.com",
    # Misc commercial
    "noreply@girlscouts.org",
    "donotreply@kent.k12.wa.us",
    "noreply@kent.k12.wa.us",
    "no-reply@kent.k12.wa.us",
    "@kent.k12.wa.us",  # catch-all for all school district variants
    "noresponse@email.interactivebrokers.com",
    "no-reply@idealist.org",
    "no-reply@mail.yelp.com",
    "mcinfo@ups.com",
    "email@mail.salesforce.com",
    "noreply@advancedmd.com",
    "hello@mail.grammarly.com",
    "aditya.verma@imcsgroup.net",
    "support@educative.io",
    # New additions from observed traffic
    "mail@eg.expedia.com",
    "info@meetup.com",
    "noreply@buzzfeed.com",
    "noreply@medium.com",
    "newsletters@medium.com",
    "hello@medium.com",
    "no-reply@imagequix.com",
    "no-reply@email.alltrails.com",
    "auto_reply@mailer.wexhealth.com",
    "pbsupdates@newsletters.pbs.org",
    "marriottbonvoy@email-marriott.com",
    "noreply@uber.com",
    "no-reply@indeed.com",
    "googlealerts-noreply@google.com",
    # Generic marketing / noreply patterns (match by domain)
    "@reply.nextdoor",
    "@email.nextdoor",
    "@indeedemail.com",
    "@instacartemail.com",
    "@news.temuemail.com",
    "@mail.grammarly.com",
    "@reply.usatoday.com",
    "@message.bloomberg.com",
]


def _is_spam(sender_email: str) -> bool:
    """Return True if the sender matches a known spam/irrelevant pattern."""
    sender_lower = sender_email.lower().strip()
    for pattern in _SPAM_SENDER_PATTERNS:
        if pattern in sender_lower:
            return True
    return False


# ── Sponsorship dedup helper ───────────────────────────────────────────

def _handle_sponsorship_dedup(msg: dict):
    """
    If the incoming email subject matches the configured sponsorship
    outreach subject, remove the sender's email from the Nonprofits
    worksheet in the sponsorship Google Sheet.
    """
    expected_subject = settings.sponsor_email_subject
    if not expected_subject:
        return

    actual_subject = msg.get("subject", "")
    # Normalize: strip Re:/Fwd: prefixes and whitespace for comparison
    import re
    normalized = re.sub(r"^(Re|Fwd?|RE|FWD?)\s*:\s*", "", actual_subject).strip()

    if normalized.lower() != expected_subject.lower():
        return

    sender_email = msg.get("sender_email", "")
    if not sender_email:
        logger.warning("Sponsorship subject matched but no sender email found.")
        return

    logger.info(
        "Sponsorship email subject detected from %s — removing from Nonprofits sheet.",
        sender_email,
    )

    deleted = delete_nonprofit_row_by_email(
        sheet_url=settings.sponsor_sheet_url,
        sheet_name=settings.sponsor_sheet_name,
        service_account_file=settings.sponsor_service_account_file,
        email=sender_email,
    )

    if deleted:
        logger.info("Removed %s from Nonprofits sheet.", sender_email)
    else:
        logger.info(
            "Email %s not found in Nonprofits sheet (may have been removed already).",
            sender_email,
        )


class EmailPoller:
    """Orchestrates one cycle of the email processing pipeline."""

    def __init__(self):
        self.classifier = PhiClassifier()
        self.kb_manager = KnowledgeBaseManager()

    def run_once(self):
        """
        Execute one full poll cycle:
          auth → fetch → (classify → route → respond/escalate) per message
        """
        logger.info("=== Starting poll cycle ===")

        # 1. Auth
        try:
            validate_gmail_credentials()
        except Exception as exc:
            logger.error("Gmail auth failed: %s — skipping cycle", exc)
            return

        # 2. Fetch unread
        messages = fetch_unread(top=50)
        if not messages:
            logger.info("No unread messages found.")
            return

        logger.info("Fetched %d unread message(s)", len(messages))

        # 3. Process each message
        for msg in messages:
            try:
                self._process_message(msg)
            except Exception as exc:
                logger.exception(
                    "Error processing message %s: %s", msg.get("id", "?"), exc
                )
                # Continue with the next message — don't crash the cycle

        logger.info("=== Poll cycle complete ===")

    def _process_message(self, msg: dict):
        """Classify, route, and respond to a single email."""

        # ── Spam filter: move known irrelevant senders to SPAM ────────
        sender = msg.get("sender_email", "")
        if _is_spam(sender) and not _is_safe(sender):
            logger.info(
                "Spam detected from %s — moving message %s to SPAM folder",
                sender, msg["id"][:12],
            )
            move_to_spam(msg["id"])
            return

        # ── Bounce pre-check: skip LLM, route directly ─────────────────
        if _is_bounce(msg):
            logger.info(
                "Bounce pre-detected from %s (subject: %s) — routing directly",
                sender, msg.get("subject", "")[:40],
            )
            classification = {
                "intent": "bounce",
                "confidence": 1.0,
                "slots": {},
                "suggested_kb_query": "",
                "requires_human": False,
            }
            result = route(msg, classification, [])
            logger.info(
                "Done: msg=%s action=%s handler=%s",
                msg["id"][:12],
                result.get("action", "?"),
                result.get("handler", "?"),
            )
            return

        conv_id = msg.get("conversationId", msg["id"])
        logger.info(
            "Processing message %s (conv=%s, from=%s)",
            msg["id"][:12],
            conv_id[:12],
            msg["sender_email"],
        )

        # 3a. Classify
        classification = self.classifier.classify(msg["body_text"])
        logger.debug(
            "Classification: intent=%s confidence=%.2f",
            classification.get("intent", "?"),
            classification.get("confidence", 0.0),
        )

        # ── Safe-sender override: never spam-classify trusted senders ─
        if classification.get("intent") == "spam" and _is_safe(sender):
            logger.info(
                "Safe sender %s was classified as spam — overriding to general",
                sender,
            )
            classification["intent"] = "general"
            classification["confidence"] = 0.5  # force human review

        # 3b. KB retrieval for non-dropout intents
        kb_hits = []
        intent = classification.get("intent", "")
        if intent not in ("volunteer_dropout", "unclear"):
            kb_query = classification.get("suggested_kb_query", "")
            if kb_query:
                kb_hits = self.kb_manager.search(kb_query, top_k=3)
                logger.debug("KB hits: %d", len(kb_hits))

        # 3c. Route
        result = route(msg, classification, kb_hits)

        # 3d. If the subject matches the sponsorship outreach email,
        #     remove the sender from the Nonprofits sheet (dedup).
        _handle_sponsorship_dedup(msg)

        # 3e. Send response if the router composed one
        if result.get("action") == "sent" and result.get("response"):
            from email_monitor.composer import compose_and_send

            compose_and_send(
                to_address=msg["sender_email"],
                subject=f"Re: {msg['subject']}",
                body_html=result["response"],
            )

        logger.info(
            "Done: msg=%s action=%s handler=%s",
            msg["id"][:12],
            result.get("action", "?"),
            result.get("handler", "?"),
        )


# ── Scheduler lifecycle ──────────────────────────────────────────────────

_scheduler: BackgroundScheduler | None = None


def start_scheduler():
    """Create and start the APScheduler background scheduler."""
    global _scheduler

    # Ensure DB is initialized
    get_connection()

    # Init KB / Milvus
    kb = KnowledgeBaseManager()
    kb.init_milvus()
    if kb.check_reindex_needed():
        kb.index_documents()
    else:
        logger.info("KB is up to date; skipping index.")

    poller = EmailPoller()

    _scheduler = BackgroundScheduler(daemon=True)
    _scheduler.add_job(
        poller.run_once,
        trigger="interval",
        minutes=settings.poll_interval_minutes,
        id="email_poll",
        replace_existing=True,
    )

    # Run once immediately on startup
    _scheduler.add_job(
        poller.run_once,
        trigger="date",
        id="email_poll_initial",
        run_date=None,  # as soon as possible
    )

    _scheduler.start()
    logger.info(
        "Scheduler started — polling every %d minutes",
        settings.poll_interval_minutes,
    )


def stop_scheduler():
    """Gracefully shut down the scheduler."""
    global _scheduler
    if _scheduler is not None:
        logger.info("Stopping scheduler…")
        _scheduler.shutdown(wait=False)
        _scheduler = None
