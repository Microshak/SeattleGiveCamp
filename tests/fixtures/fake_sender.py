"""A fake send path for the PRD 46 tests — the only sender that ever "sends".

The worker takes an injected sender and *never* constructs a mailer.  Every test
that exercises a send path passes this object, so the suite needs no SMTP, no
credentials and no network.
"""

from __future__ import annotations

import threading
from typing import Any, Mapping, Optional

from app.worker import OutboundMessage, SendResult


class FakeSender:
    """Records messages and returns a scripted outcome per recipient address."""

    provider = "none"

    def __init__(
        self, outcomes: Optional[Mapping[str, Any]] = None
    ) -> None:
        #: address -> "sent" | "bounce" | "complaint" | "failed" | SendResult
        self.outcomes = dict(outcomes or {})
        self.sent: list[OutboundMessage] = []
        self._lock = threading.Lock()

    def send(self, message: OutboundMessage) -> SendResult:
        with self._lock:
            self.sent.append(message)
            number = len(self.sent)
        outcome = self.outcomes.get(message.recipient_email, "sent")
        if isinstance(outcome, SendResult):
            return outcome
        text = str(outcome or "sent")
        if text in ("bounce", "bounced", "hard_bounce"):
            return SendResult(
                status="bounce", reason="550 5.1.1 recipient address does not exist"
            )
        if text in ("complaint", "spam_complaint"):
            return SendResult(status="complaint", reason="marked as spam")
        if text == "failed":
            return SendResult(status="failed", reason="temporary sender failure")
        return SendResult(
            status="sent", message_id=f"<fake-{number}@example.test>"
        )


__all__ = ["FakeSender"]
