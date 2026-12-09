"""
LangGraph Email Processing Graph

Replaces the APScheduler + manual handler dispatch pattern with a
structured LangGraph state graph.  Phoenix traces every node transition
automatically when phoenix_setup.setup_phoenix() has been called.

Graph flow:

  START
    │
    ▼
  fetch_emails ──────→ (no unread) → END
    │
    ▼
  prefilter      ←───── loop over batch ──────┐
    ├─ spam  → mark_spam → next_email         │
    ├─ bounce → handle_bounce → next_email    │
    └─ ok    → classify                       │
                 │                             │
                 ▼                             │
            safe_override                      │
                 │                             │
                 ▼                             │
            kb_retrieval                       │
                 │                             │
                 ▼                             │
            route_by_intent                    │
     ┌───────────┼───────────┐                 │
     ▼           ▼           ▼                 │
  volunteer   sponsor    event_question        │
     │           │           │                 │
     ▼           ▼           ▼                 │
  media      general/unclear                   │
     │           │                             │
     ▼           ▼                             │
  escalate    send_response ───────────────────┘
     │           │
     ▼           ▼
  (interrupt)  next_email
"""

import csv
import json
import logging
import os
import re
import tempfile
from typing import Annotated, Literal, Optional

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.checkpoint.memory import InMemorySaver
from typing_extensions import TypedDict

from email_monitor.auth import validate_gmail_credentials
from email_monitor.classifier import PhiClassifier
from email_monitor.composer import compose_and_send
from email_monitor.config import settings
from email_monitor.db import (
    append_intent,
    append_message,
    get_or_create_thread,
    log_response,
    update_thread,
)
from email_monitor.kb import KnowledgeBaseManager, SIMILARITY_THRESHOLD
from email_monitor.poller import delete_email, fetch_unread, move_to_spam
from email_monitor import ledger
from email_monitor.templates import ResponseTemplates

logger = logging.getLogger(__name__)

# ── Shared instances (created once on module load) ──────────────────────
classifier = PhiClassifier()
templates = ResponseTemplates()
kb = KnowledgeBaseManager()

# ── Spam / bounce patterns (moved from scheduler.py) ────────────────────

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

_SAFE_SENDERS = [
    "your-email@gmail.com",
    "@seattlegivecamp.org",
]

_SPAM_SENDER_PATTERNS = [
    # Nextdoor
    "no-reply@rs.email.nextdoor.com",
    "no-reply@is.email.nextdoor.com",
    "reply@ss.email.nextdoor.com",
    "@reply.nextdoor",
    "@email.nextdoor",
    # Indeed
    "donotreply@jobalert.indeed.com",
    "donotreply@match.indeed.com",
    "alert@indeed.com",
    "@indeedemail.com",
    # Instacart
    "no-reply@customers.instacartemail.com",
    "no-reply@instacart.com",
    "@instacartemail.com",
    # Social / marketing
    "close_friend_updates@facebookmail.com",
    "no-reply@n.dribbble.com",
    "email@news.temuemail.com",
    "@news.temuemail.com",
    "hello@news.hims.com",
    "uber@uber.com",
    "voice-noreply@google.com",
    # Newsletters
    "DailyBriefing@reply.usatoday.com",
    "subscriptions@message.bloomberg.com",
    "@message.bloomberg.com",
    # Misc commercial
    "noreply@girlscouts.org",
    "donotreply@kent.k12.wa.us",
    "noreply@kent.k12.wa.us",
    "no-reply@kent.k12.wa.us",
    "@kent.k12.wa.us",
    "noresponse@email.interactivebrokers.com",
    "no-reply@idealist.org",
    "no-reply@mail.yelp.com",
    "mcinfo@ups.com",
    "email@mail.salesforce.com",
    "noreply@advancedmd.com",
    "hello@mail.grammarly.com",
    "@mail.grammarly.com",
    "support@educative.io",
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
    "@reply.usatoday.com",
]


# ── State Definition ────────────────────────────────────────────────────

class EmailState(TypedDict):
    """State carried through the LangGraph email processing pipeline."""

    # Batch of unread messages from IMAP
    messages: list[dict]

    # Index pointer for current message in the batch
    msg_index: int

    # Current message being processed
    current_msg: dict

    # LLM classification output (intent, confidence, slots, etc.)
    classification: dict

    # Milvus KB search results
    kb_hits: list[dict]

    # Final action result for the current message
    action: str  # sent | escalated | moved_to_spam | deleted | skipped

    # Handler type (template, phi_draft, human_relay, spam_handler)
    handler: str

    # Response body (if we drafted/sent one)
    response_body: str

    # Whether this message was escalated to human
    escalated: bool

    # Whether the entire poll cycle is done
    cycle_complete: bool


# ── Helper Functions ─────────────────────────────────────────────────────

def _is_spam(sender_email: str) -> bool:
    sender_lower = sender_email.lower().strip()
    for pattern in _SPAM_SENDER_PATTERNS:
        if pattern in sender_lower:
            return True
    return False


def _is_safe(sender_email: str) -> bool:
    sender_lower = sender_email.lower().strip()
    for pattern in _SAFE_SENDERS:
        if pattern in sender_lower:
            return True
    return False


def _is_bounce(msg: dict) -> bool:
    sender = msg.get("sender_email", "").lower()
    subject = msg.get("subject", "").lower()
    for pattern in _BOUNCE_SENDERS:
        if pattern in sender:
            return True
    for pattern in _BOUNCE_SUBJECTS:
        if pattern in subject:
            return True
    return False


def _handle_sponsorship_dedup(msg: dict):
    expected_subject = settings.sponsor_email_subject
    if not expected_subject:
        return
    actual_subject = msg.get("subject", "")
    normalized = re.sub(r"^(Re|Fwd?|RE|FWD?)\s*:\s*", "", actual_subject).strip()
    if normalized.lower() != expected_subject.lower():
        return
    sender_email = msg.get("sender_email", "")
    if not sender_email:
        return
    logger.info("Sponsorship reply detected from %s — recording a manual suppression", sender_email)
    ledger.record_sponsor_reply(sender_email)


def _format_kb_context(kb_hits: list[dict]) -> str:
    """Format Milvus KB hits into a text block for the LLM draft prompt."""
    parts = []
    for hit in kb_hits:
        title = hit.get("title", "Untitled")
        body = hit.get("body", "")
        score = hit.get("score", 0)
        parts.append(f"--- {title} (relevance: {score:.2f}) ---\n{body}")
    return "\n\n".join(parts)


# ── Graph Nodes ──────────────────────────────────────────────────────────


def node_fetch_emails(state: EmailState) -> dict:
    """Fetch unread messages from IMAP. Sets cycle_complete if none found."""
    logger.info("=== Starting poll cycle ===")
    validate_gmail_credentials()
    messages = fetch_unread(top=50)
    logger.info("Fetched %d unread message(s)", len(messages))

    if not messages:
        logger.info("No unread messages — cycle complete.")
        return {"messages": [], "msg_index": 0, "cycle_complete": True}

    return {
        "messages": messages,
        "msg_index": 0,
        "cycle_complete": False,
    }


def node_load_current_msg(state: EmailState) -> dict:
    """Load the current message from the batch into current_msg."""
    idx = state.get("msg_index", 0)
    messages = state.get("messages", [])

    if idx >= len(messages):
        return {"cycle_complete": True}

    msg = messages[idx]
    logger.info(
        "Processing message %s (conv=%s, from=%s)",
        msg.get("id", "?"),
        str(msg.get("conversationId", ""))[:20],
        msg.get("sender_email", "?"),
    )

    # Reset per-message fields
    return {
        "current_msg": msg,
        "classification": {},
        "kb_hits": [],
        "action": "",
        "handler": "",
        "response_body": "",
        "escalated": False,
    }


def node_prefilter(state: EmailState) -> dict:
    """
    Pre-filter: check spam patterns first, then bounce patterns.
    Returns routing decision for conditional edge.
    """
    msg = state["current_msg"]
    sender = msg.get("sender_email", "")

    if _is_spam(sender) and not _is_safe(sender):
        logger.info("Spam detected from %s — marking as spam", sender)
        return {"action": "moved_to_spam", "handler": "spam_handler"}

    if _is_bounce(msg):
        logger.info("Bounce detected from %s — handling", sender)
        return {
            "classification": {"intent": "bounce", "confidence": 1.0},
        }

    return {}  # continue to classify


def node_classify(state: EmailState) -> dict:
    """Classify the email using the local LLM."""
    msg = state["current_msg"]
    body = msg.get("body_text", "")

    classification = classifier.classify(body)

    logger.info(
        "Classified: intent=%s confidence=%.2f",
        classification.get("intent", "?"),
        classification.get("confidence", 0.0),
    )

    return {"classification": classification}


def node_safe_override(state: EmailState) -> dict:
    """If a safe sender was classified as spam, override to general."""
    msg = state["current_msg"]
    classification = state["classification"]

    if classification.get("intent") == "spam" and _is_safe(msg.get("sender_email", "")):
        logger.info(
            "Safe sender %s classified as spam — overriding to general",
            msg.get("sender_email"),
        )
        return {
            "classification": {
                **classification,
                "intent": "general",
                "confidence": 0.5,
                "requires_human": True,
            }
        }

    return {}


def node_kb_retrieval(state: EmailState) -> dict:
    """Search the knowledge base for relevant context."""
    classification = state["classification"]
    intent = classification.get("intent", "")

    # Skip KB for dropouts, unclear, and intents that don't benefit
    if intent in ("volunteer_dropout", "unclear", "spam", "bounce"):
        return {"kb_hits": []}

    query = classification.get("suggested_kb_query", "")
    if not query:
        # Fallback: use the email body as query
        query = state["current_msg"].get("body_text", "")

    # For sponsor inquiries, don't apply similarity threshold (want all info)
    if intent == "sponsor_inquiry":
        hits = kb.search(query, top_k=3)
        # Return all hits regardless of score for sponsors
    else:
        hits = kb.search(query, top_k=3)
        # Filtered by SIMILARITY_THRESHOLD inside kb.search()

    logger.info(
        "KB search: %d hits for query=%r", len(hits), query[:60]
    )
    return {"kb_hits": hits}


def node_route_by_intent(state: EmailState) -> dict:
    """
    Dispatch to the appropriate handler based on intent.
    Returns the node name to transition to via conditional edge.
    """
    classification = state["classification"]
    intent = classification.get("intent", "general")
    confidence = classification.get("confidence", 0.0)

    # Confidence gate: low confidence always escalates
    if intent not in ("bounce", "spam") and confidence < settings.confidence_review:
        return {
            "action": "escalated",
            "handler": "human_relay",
            "escalated": True,
        }

    # Otherwise, the conditional edge will route to the specific handler
    return {}


def node_handle_spam(state: EmailState) -> dict:
    """Move spam email to SPAM folder and log."""
    msg = state["current_msg"]
    move_to_spam(msg["id"])
    logger.info("Moved %s to SPAM folder", msg["id"])

    return {
        "action": "moved_to_spam",
        "handler": "spam_handler",
        "response_body": "",
        "escalated": False,
    }


def node_handle_bounce(state: EmailState) -> dict:
    """Handle bounce: delete from inbox, record a suppression, notify."""
    msg = state["current_msg"]

    delete_email(msg["id"])
    logger.info("Deleted bounce email %s", msg["id"])

    # Record a suppression for the *recipient* extracted from the bounce body,
    # never the mailer-daemon sender header.
    try:
        bounced_email = ledger.extract_bounced_address(msg, state.get("classification"))
        if bounced_email:
            campaign = ledger.campaign_for_subject(msg.get("subject", ""))
            ledger.record_bounce(
                bounced_email,
                detail=msg.get("body_text", "")[:500],
                campaign_slug=None if campaign == "unmatched" else campaign,
            )
        else:
            logger.warning("Bounce had no extractable recipient; no suppression recorded")
    except Exception as exc:
        logger.warning("Failed to record bounce suppression: %s", exc)

    # Send Telegram alert
    try:
        from email_monitor.telegram_bot import send_bounce_alert
        import asyncio
        loop = asyncio.new_event_loop()
        loop.run_until_complete(
            send_bounce_alert(msg, state["classification"], True)
        )
    except Exception as exc:
        logger.warning("Failed to send bounce alert: %s", exc)

    return {
        "action": "deleted",
        "handler": "bounce_handler",
        "response_body": "",
        "escalated": False,
    }


def node_handle_volunteer_dropout(state: EmailState) -> dict:
    """Handle volunteer dropout: check CSV, remove row, send confirmation."""
    msg = state["current_msg"]
    email = msg.get("sender_email", "")

    csv_path = settings.volunteer_csv
    escalated = False
    response = ""

    if not os.path.exists(csv_path):
        response = templates.volunteer_not_found(email)
        escalated = True
    else:
        found = False
        rows = []
        with open(csv_path, "r", newline="") as f:
            reader = csv.reader(f)
            rows = list(reader)

        new_rows = []
        for row in rows:
            # Search for email in any column (case-insensitive)
            if any(email.lower() in cell.lower() for cell in row if cell):
                found = True
                logger.info("Removing %s from volunteer CSV", email)
            else:
                new_rows.append(row)

        if found:
            # Atomic write via tempfile
            fd, tmpname = tempfile.mkstemp(dir=os.path.dirname(csv_path))
            with os.fdopen(fd, "w", newline="") as f:
                writer = csv.writer(f)
                writer.writerows(new_rows)
            os.replace(tmpname, csv_path)
            response = templates.volunteer_dropout_confirmation(
                msg.get("sender_name", "Volunteer")
            )
        else:
            response = templates.volunteer_not_found(email)
            escalated = True

    return {
        "action": "sent",
        "handler": "template",
        "response_body": response,
        "escalated": escalated,
    }


def _draft_and_wrap(state: EmailState) -> dict:
    """Common logic: draft a reply using KB context, wrap with footer."""
    msg = state["current_msg"]
    classification = state["classification"]
    kb_hits = state["kb_hits"]

    if not kb_hits:
        # No KB hits — escalate
        return {
            "action": "escalated",
            "handler": "human_relay",
            "response_body": "",
            "escalated": True,
        }

    kb_context = _format_kb_context(kb_hits)
    draft = classifier.draft_reply(
        kb_context=kb_context,
        original_email=msg["body_text"],
        sender_name=msg["sender_name"],
    )

    # Wrap with footer
    body = f"<html><body>{draft}</body></html>"
    body += templates.standard_footer()

    return {
        "action": "sent",
        "handler": "phi_draft",
        "response_body": body,
        "escalated": False,
    }


def node_handle_sponsor_inquiry(state: EmailState) -> dict:
    """Handle sponsor inquiry with KB draft + 501(c)(3) footer + dedup."""
    result = _draft_and_wrap(state)

    if result["action"] == "sent":
        # Add 501(c)(3) footer
        result["response_body"] += templates.sponsor_501c3_footer()
        # Dedup from Google Sheet
        _handle_sponsorship_dedup(state["current_msg"])

    return result


def node_handle_event_question(state: EmailState) -> dict:
    """Handle event question with KB lookup → draft or escalate."""
    return _draft_and_wrap(state)


def node_handle_media_inquiry(state: EmailState) -> dict:
    """Media inquiries always escalate to human."""
    logger.info("Media inquiry — escalating to human")
    return {
        "action": "escalated",
        "handler": "human_relay",
        "response_body": "",
        "escalated": True,
    }


def node_handle_general(state: EmailState) -> dict:
    """General/unclear intents: try KB draft, otherwise escalate."""
    return _draft_and_wrap(state)


def node_escalate(state: EmailState) -> dict:
    """
    Escalate to human via Telegram (fire-and-forget).

    The human replies via Telegram, which triggers telegram_bot's reply handler.
    For now, we don't pause the graph — we just send the alert and continue.
    """
    msg = state["current_msg"]
    classification = state["classification"]

    # Send the escalation via Telegram (fire-and-forget, no interrupt)
    try:
        from email_monitor.telegram_bot import send_escalation
        import asyncio

        async def _send():
            await send_escalation(msg, classification, state.get("kb_hits", []))

        loop = asyncio.new_event_loop()
        loop.run_until_complete(_send())
    except Exception as exc:
        logger.error("Failed to send Telegram escalation: %s", exc)

    return {
        "action": "escalated",
        "handler": "human_relay",
        "response_body": "",
        "escalated": True,
    }


def node_send_response(state: EmailState) -> dict:
    """Send the drafted response via SMTP."""
    msg = state["current_msg"]
    body = state.get("response_body", "")

    if not body:
        return {}  # nothing to send

    compose_and_send(
        to_address=msg["sender_email"],
        subject=f"Re: {msg.get('subject', 'Seattle GiveCamp')}",
        body_html=body,
    )

    logger.info("Sent response to %s", msg["sender_email"])
    return {}


def node_log_result(state: EmailState) -> dict:
    """Log the processing result to the SQLite audit trail."""
    msg = state["current_msg"]
    classification = state["classification"]
    kb_hits = state.get("kb_hits", [])
    action = state.get("action", "")
    handler = state.get("handler", "")
    escalated = state.get("escalated", False)
    response = state.get("response_body", "")

    thread_id = msg.get("conversationId", msg["id"])

    try:
        thread = get_or_create_thread(
            thread_id=thread_id,
            contact_email=msg["sender_email"],
            contact_name=msg["sender_name"],
        )
        append_message(thread_id, "user", msg["body_text"])
        append_intent(thread_id, classification)

        log_response(
            thread_id=thread_id,
            message_id=msg["id"],
            classification_json=json.dumps(classification),
            kb_hits=json.dumps(kb_hits),
            response_sent=response,
            handler=handler,
            escalated=int(escalated),
        )

        if escalated:
            update_thread(thread_id, status="escalated")
        elif action == "sent":
            update_thread(thread_id, status="resolved")

    except Exception as exc:
        logger.error("Failed to log result for msg %s: %s", msg.get("id"), exc)

    logger.info("Done: msg=%s action=%s handler=%s", msg.get("id"), action, handler)
    return {}


def node_next_email(state: EmailState) -> dict:
    """Advance to the next email in the batch or complete the cycle."""
    idx = state.get("msg_index", 0) + 1
    messages = state.get("messages", [])

    if idx >= len(messages):
        logger.info("=== Poll cycle complete ===")
        return {"msg_index": idx, "cycle_complete": True}

    return {"msg_index": idx, "cycle_complete": False}


# ── Routing Functions (for conditional edges) ────────────────────────────


def route_after_prefilter(state: EmailState) -> Literal[
    "node_handle_spam", "node_handle_bounce", "node_classify"
]:
    """After prefilter, decide: spam → handle_spam, bounce → handle_bounce, else classify."""
    action = state.get("action", "")
    classification = state.get("classification", {})

    if action == "moved_to_spam":
        return "node_handle_spam"

    if classification.get("intent") == "bounce":
        return "node_handle_bounce"

    return "node_classify"


def route_after_fetch(state: EmailState) -> Literal["node_load_current_msg", "__end__"]:
    """After fetch: if cycle complete, end; otherwise load next message."""
    if state.get("cycle_complete"):
        return "__end__"
    return "node_load_current_msg"


def route_after_next(state: EmailState) -> Literal["node_load_current_msg", "__end__"]:
    """After advancing the index: continue or end."""
    if state.get("cycle_complete"):
        return "__end__"
    return "node_load_current_msg"


def route_by_intent(state: EmailState) -> Literal[
    "node_handle_spam",
    "node_handle_bounce",
    "node_handle_volunteer_dropout",
    "node_handle_sponsor_inquiry",
    "node_handle_event_question",
    "node_handle_media_inquiry",
    "node_handle_general",
    "node_escalate",
]:
    """
    Route to the appropriate handler node based on classification intent.
    If already escalated (low confidence), skip to escalate node.
    """
    if state.get("escalated"):
        return "node_escalate"

    intent = state.get("classification", {}).get("intent", "general")

    handler_map = {
        "spam": "node_handle_spam",
        "bounce": "node_handle_bounce",
        "volunteer_dropout": "node_handle_volunteer_dropout",
        "sponsor_inquiry": "node_handle_sponsor_inquiry",
        "event_question": "node_handle_event_question",
        "media_inquiry": "node_handle_media_inquiry",
        "general": "node_handle_general",
        "unclear": "node_handle_general",
    }

    return handler_map.get(intent, "node_handle_general")


def route_after_handler(state: EmailState) -> Literal[
    "node_send_response", "node_escalate", "node_log_result"
]:
    """After handling: send if we have a response, escalate if needed, then log."""
    action = state.get("action", "")
    escalated = state.get("escalated", False)

    if escalated:
        return "node_escalate"

    if action == "sent" and state.get("response_body"):
        return "node_send_response"

    # Spam/bounces go straight to log
    return "node_log_result"


# ── Build the Graph ──────────────────────────────────────────────────────


def build_email_graph() -> CompiledStateGraph:
    """
    Build and compile the email processing LangGraph.

    Returns a compiled StateGraph ready for invocation.
    """
    workflow = StateGraph(EmailState)

    # Add all nodes
    workflow.add_node("node_fetch_emails", node_fetch_emails)
    workflow.add_node("node_load_current_msg", node_load_current_msg)
    workflow.add_node("node_prefilter", node_prefilter)
    workflow.add_node("node_classify", node_classify)
    workflow.add_node("node_safe_override", node_safe_override)
    workflow.add_node("node_kb_retrieval", node_kb_retrieval)
    workflow.add_node("node_route_by_intent", node_route_by_intent)

    # Handler nodes
    workflow.add_node("node_handle_spam", node_handle_spam)
    workflow.add_node("node_handle_bounce", node_handle_bounce)
    workflow.add_node("node_handle_volunteer_dropout", node_handle_volunteer_dropout)
    workflow.add_node("node_handle_sponsor_inquiry", node_handle_sponsor_inquiry)
    workflow.add_node("node_handle_event_question", node_handle_event_question)
    workflow.add_node("node_handle_media_inquiry", node_handle_media_inquiry)
    workflow.add_node("node_handle_general", node_handle_general)

    # Escalation and response
    workflow.add_node("node_escalate", node_escalate)
    workflow.add_node("node_send_response", node_send_response)

    # Logging and iteration
    workflow.add_node("node_log_result", node_log_result)
    workflow.add_node("node_next_email", node_next_email)

    # ── Edges ─────────────────────────────────────────────────────────

    # Entry
    workflow.add_edge(START, "node_fetch_emails")

    # After fetch: either load a message or end
    workflow.add_conditional_edges(
        "node_fetch_emails",
        route_after_fetch,
        {
            "node_load_current_msg": "node_load_current_msg",
            "__end__": END,
        },
    )

    # Load → prefilter
    workflow.add_edge("node_load_current_msg", "node_prefilter")

    # Prefilter → spam / bounce / classify
    workflow.add_conditional_edges(
        "node_prefilter",
        route_after_prefilter,
        {
            "node_handle_spam": "node_handle_spam",
            "node_handle_bounce": "node_handle_bounce",
            "node_classify": "node_classify",
        },
    )

    # Classify → safe override → KB → route
    workflow.add_edge("node_classify", "node_safe_override")
    workflow.add_edge("node_safe_override", "node_kb_retrieval")
    workflow.add_edge("node_kb_retrieval", "node_route_by_intent")

    # Route to intent handlers
    workflow.add_conditional_edges(
        "node_route_by_intent",
        route_by_intent,
        {
            "node_handle_spam": "node_handle_spam",
            "node_handle_bounce": "node_handle_bounce",
            "node_handle_volunteer_dropout": "node_handle_volunteer_dropout",
            "node_handle_sponsor_inquiry": "node_handle_sponsor_inquiry",
            "node_handle_event_question": "node_handle_event_question",
            "node_handle_media_inquiry": "node_handle_media_inquiry",
            "node_handle_general": "node_handle_general",
            "node_escalate": "node_escalate",
        },
    )

    # Handler completion → send or escalate or log
    for handler_node in [
        "node_handle_spam",
        "node_handle_bounce",
        "node_handle_volunteer_dropout",
        "node_handle_sponsor_inquiry",
        "node_handle_event_question",
        "node_handle_media_inquiry",
        "node_handle_general",
    ]:
        workflow.add_conditional_edges(
            handler_node,
            route_after_handler,
            {
                "node_send_response": "node_send_response",
                "node_escalate": "node_escalate",
                "node_log_result": "node_log_result",
            },
        )

    # After send or escalate → log
    workflow.add_edge("node_send_response", "node_log_result")
    workflow.add_edge("node_escalate", "node_log_result")

    # After log → next email
    workflow.add_edge("node_log_result", "node_next_email")

    # After next → load or end
    workflow.add_conditional_edges(
        "node_next_email",
        route_after_next,
        {
            "node_load_current_msg": "node_load_current_msg",
            "__end__": END,
        },
    )

    # Compile with InMemorySaver checkpointer
    checkpointer = InMemorySaver()
    app = workflow.compile(checkpointer=checkpointer)

    return app


# ── Singleton ────────────────────────────────────────────────────────────

_graph: Optional[CompiledStateGraph] = None


def get_graph() -> CompiledStateGraph:
    """Return the singleton compiled graph instance."""
    global _graph
    if _graph is None:
        _graph = build_email_graph()
    return _graph
