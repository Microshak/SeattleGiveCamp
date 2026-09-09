"""
LLM Server Manager — ensures the local llama.cpp server is running.

Shared by FormFillerouter and sponsorship-spider.
Call ensure_llm_server() at startup to start the server if it's not already running.
"""

import logging
import subprocess
import sys
import time
from pathlib import Path

import requests

logger = logging.getLogger(__name__)

LLM_SERVER_DIR = Path(__file__).resolve().parent
LLM_SH = LLM_SERVER_DIR / "llm.sh"

DEFAULT_URL = "http://localhost:8080"
STARTUP_TIMEOUT = 60.0  # seconds to wait for server to become ready


def is_server_running(base_url: str = DEFAULT_URL) -> bool:
    """Check if the LLM server is already accepting requests."""
    try:
        r = requests.get(f"{base_url}/v1/models", timeout=3)
        return r.status_code == 200
    except Exception:
        return False


def ensure_llm_server(base_url: str = DEFAULT_URL,
                      timeout: float = STARTUP_TIMEOUT) -> bool:
    """
    Ensure the LLM server is running. Starts it if needed.

    Returns True if the server is ready (was already running or started successfully).
    Returns False if it could not be started or did not become ready within the timeout.
    """
    if is_server_running(base_url):
        logger.info("LLM server already running at %s", base_url)
        return True

    if not LLM_SH.is_file():
        logger.error("llm.sh not found at %s", LLM_SH)
        return False

    logger.info("Starting LLM server (%s)...", LLM_SH)
    try:
        proc = subprocess.Popen(  # noqa: F841 (intentionally kept alive)
            ["bash", str(LLM_SH)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except Exception as e:
        logger.error("Failed to start LLM server: %s", e)
        return False

    # Wait for the server to become ready
    deadline = time.time() + timeout
    while time.time() < deadline:
        if is_server_running(base_url):
            logger.info("LLM server is ready at %s", base_url)
            return True
        time.sleep(1)

    logger.warning(
        "LLM server did not become ready within %.0f seconds at %s",
        timeout, base_url,
    )
    return False
