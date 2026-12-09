"""
Phoenix Observability Setup for the Email Monitor.

Wires up OpenInference tracing via the Phoenix OTel collector.
Supports both:
  - Self-hosted Phoenix (container at PHOENIX_COLLECTOR_ENDPOINT)
  - Phoenix Cloud (https://app.phoenix.arize.com)

Usage:
    from email_monitor.phoenix_setup import setup_phoenix
    setup_phoenix()  # call once at startup, before any LangGraph invocations

Environment variables:
    PHOENIX_COLLECTOR_ENDPOINT  — OTLP/gRPC endpoint (default: http://localhost:4317)
    PHOENIX_API_KEY             — Cloud API key (optional, for Phoenix Cloud)
    PHOENIX_PROJECT_NAME        — Project name in Phoenix UI (default: "email-monitor")
"""

import logging
import os

logger = logging.getLogger(__name__)

_tracer_provider = None


def setup_phoenix() -> bool:
    """
    Initialize Phoenix tracing. Returns True if tracing is active.

    For self-hosted: set PHOENIX_COLLECTOR_ENDPOINT to your container
    (e.g. http://localhost:4317 for the default gRPC collector).

    For Phoenix Cloud: set PHOENIX_COLLECTOR_ENDPOINT=https://app.phoenix.arize.com
    and PHOENIX_API_KEY to your API key.
    """
    global _tracer_provider

    collector_endpoint = os.environ.get(
        "PHOENIX_COLLECTOR_ENDPOINT", "http://localhost:4317"
    )

    project_name = os.environ.get("PHOENIX_PROJECT_NAME", "email-monitor")

    try:
        from phoenix.otel import register

        # Configure endpoint and optional API key headers
        if "PHOENIX_API_KEY" in os.environ:
            os.environ["PHOENIX_CLIENT_HEADERS"] = (
                f"api_key={os.environ['PHOENIX_API_KEY']}"
            )

        _tracer_provider = register(
            project_name=project_name,
            auto_instrument=True,  # auto-instruments LangChain/LangGraph
        )

        logger.info(
            "Phoenix tracing enabled — project=%s, endpoint=%s",
            project_name,
            collector_endpoint,
        )
        return True

    except ImportError:
        logger.warning(
            "Phoenix/OpenInference packages not installed. "
            "Run: pip install arize-phoenix openinference-instrumentation-langchain"
        )
        return False
    except Exception as exc:
        logger.warning("Phoenix tracing unavailable: %s", exc)
        return False


def shutdown_phoenix() -> None:
    """Gracefully shut down the Phoenix tracer provider."""
    global _tracer_provider
    if _tracer_provider is not None:
        try:
            _tracer_provider.shutdown()
        except Exception:
            pass
        _tracer_provider = None
