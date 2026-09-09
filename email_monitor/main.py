#!/usr/bin/env python3
"""
Seattle GiveCamp Email Monitoring & Response System — Entry Point.

Runs the LangGraph email processing pipeline on an interval (APScheduler)
with Arize Phoenix tracing for full observability.

Usage:
    cd /home/microshak/Source/SeattleGiveCamp
    python -m email_monitor.main
"""

import logging
import signal
import sys
from threading import Event

from apscheduler.schedulers.background import BackgroundScheduler

from email_monitor.config import settings
from email_monitor.graph import get_graph
from email_monitor.kb import KnowledgeBaseManager
from email_monitor.phoenix_setup import setup_phoenix, shutdown_phoenix
from email_monitor.telegram_bot import start_polling, stop as stop_telegram

# ── Logging ──────────────────────────────────────────────────────────────

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%dT%H:%M:%S",
    stream=sys.stdout,
)

# Suppress repetitive OpenInference "Unable to determine message role" warnings
logging.getLogger("openinference.instrumentation.langchain._tracer").setLevel(logging.ERROR)
logger = logging.getLogger(__name__)

# Shutdown event for graceful termination
_shutdown_event = Event()
_scheduler: BackgroundScheduler | None = None


def _handle_signal(signum, frame):
    if _shutdown_event.is_set():
        logger.warning("Already shutting down — forcing exit.")
        sys.exit(1)
    logger.info("Received signal %d — shutting down…", signum)
    _shutdown_event.set()


def _run_poll_cycle():
    """
    Execute one full poll cycle using the LangGraph pipeline.

    This is the function called by APScheduler on each interval tick.
    The graph is invoked with a fresh state for each cycle.
    """
    try:
        graph = get_graph()

        # Thread ID for this specific invocation — used by checkpointer
        # to track state across cycles. We use a fixed ID so the checkpointer
        # doesn't leak memory across cycles.
        config = {"configurable": {"thread_id": "poll-cycle"}}

        initial_state = {
            "messages": [],
            "msg_index": 0,
            "current_msg": {},
            "classification": {},
            "kb_hits": [],
            "action": "",
            "handler": "",
            "response_body": "",
            "escalated": False,
            "cycle_complete": False,
        }

        # Stream through the graph — Phoenix captures every step
        for event in graph.stream(initial_state, config):
            # Each event is a dict like {"node_name": {"field": value, ...}}
            node_name = list(event.keys())[0] if event else "?"
            logger.debug("Graph step: %s", node_name)

    except Exception as exc:
        logger.error("Poll cycle failed: %s", exc, exc_info=True)


def _init_kb():
    """Initialize the knowledge base (Milvus) on startup."""
    try:
        kb = KnowledgeBaseManager()
        kb.init_milvus()
        if kb.check_reindex_needed():
            logger.info("KB files changed — reindexing…")
            count = kb.index_documents()
            logger.info("KB indexed: %d documents", count)
        else:
            logger.info("KB index is up to date.")
    except Exception as exc:
        logger.warning("KB initialization skipped: %s", exc)


def main():
    global _scheduler

    print("=" * 60)
    print("  Seattle GiveCamp Email Monitor  (LangGraph + Phoenix)")
    print(f"  Poll interval: {settings.poll_interval_minutes} min")
    print(f"  Confidence: auto ≥{settings.confidence_auto}, review ≥{settings.confidence_review}")
    print("=" * 60)

    # ── Initialize Phoenix tracing ────────────────────────────────────
    phoenix_enabled = setup_phoenix()
    if phoenix_enabled:
        print("  Phoenix tracing: ENABLED")
        print("  Open http://localhost:6006 to view traces")
    else:
        print("  Phoenix tracing: DISABLED (set PHOENIX_COLLECTOR_ENDPOINT to enable)")

    # ── Initialize Knowledge Base ─────────────────────────────────────
    _init_kb()

    # ── Register signal handlers ──────────────────────────────────────
    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)

    # ── Start Telegram bot (background thread) ────────────────────────
    if settings.telegram_bot_token and settings.telegram_chat_id:
        logger.info("Telegram bot configured — starting")
        start_polling()
    else:
        logger.warning(
            "Telegram bot not configured. Set TELEGRAM_BOT_TOKEN and "
            "TELEGRAM_CHAT_ID in .env for escalation alerts."
        )

    # ── Start scheduler ──────────────────────────────────────────────
    _scheduler = BackgroundScheduler(daemon=True)
    _scheduler.add_job(
        _run_poll_cycle,
        trigger="interval",
        minutes=settings.poll_interval_minutes,
        id="email_poll",
    )
    # Also run once immediately on startup
    _scheduler.add_job(
        _run_poll_cycle,
        trigger="date",
        id="email_poll_initial",
        run_date=None,
    )
    _scheduler.start()
    logger.info("Scheduler started (interval=%d min)", settings.poll_interval_minutes)

    # ── Wait for shutdown ────────────────────────────────────────────
    logger.info("System running. Press Ctrl+C to stop.")
    try:
        _shutdown_event.wait()
    except KeyboardInterrupt:
        pass

    # ── Graceful shutdown ────────────────────────────────────────────
    logger.info("Shutting down…")
    if _scheduler:
        _scheduler.shutdown(wait=False)
    stop_telegram()
    shutdown_phoenix()

    from email_monitor.db import close_db
    close_db()

    try:
        kb = KnowledgeBaseManager()
        kb.close()
    except Exception:
        pass

    logger.info("Goodbye.")
    sys.exit(0)


if __name__ == "__main__":
    main()
