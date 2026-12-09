"""The campaign send worker (PRD 46) — claim, render, and **never** send here.

Run it with::

    python -m app.worker --once --dry-run     # report what it would send
    python -m app.worker --heartbeat          # liveness only (deploy/sgc-worker.service)

The worker implements the pipeline the console approves: every pass picks the
next unclaimed member of one due campaign, claims it with the deterministic
``event_key`` from :mod:`sgc.claim`, renders the bound template, and hands the
message to an injected *sender*.  In this build the command line has **no
sender**: it refuses to send and the dry run only reports.  That is deliberate:

* BRIEF rule 3 — a person presses send; no worker presses it for them;
* this repository has 12 live ``GMailer/.env`` profiles and 3,918 real sends in
  its history, and nothing in this console may open an SMTP connection.

``--heartbeat`` is the one mode ``deploy/sgc-worker.service`` runs (PRD 56): one
``runs`` row a minute, so "is the worker alive" is a query the doctor makes.  It
never builds a :class:`Worker`, claims nothing, renders nothing and sends nothing.

The tests inject :class:`tests.fixtures.fake_sender.FakeSender`, which is the
only implementation that ever "sends" anything.  A future deliberate change can
pass a real sender to :class:`Worker`; nothing in this module constructs one.
"""

from __future__ import annotations

import argparse
import os
import sys
import time as time_module
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Optional, Protocol, Sequence

from bson import ObjectId

from sgc import pipeline
from sgc.claim import claim, claim_key, is_claimed
from sgc.enums import HEARTBEAT_RUN_KIND
from sgc.repo._util import as_object_id, utcnow

#: How long the loop waits when there is nothing to do.
DEFAULT_POLL_SECONDS = 5.0

#: The ``runs`` kind of the heartbeat row (PRD 56); ``sgc.cli doctor`` reads it.
HEARTBEAT_KIND = HEARTBEAT_RUN_KIND

#: One heartbeat a minute, so two missed beats is a visible stopped worker.
HEARTBEAT_SECONDS = 60.0


def _int(value: Any, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


class SenderError(RuntimeError):
    """The configured sender refused to send; the recipient is left alone."""


@dataclass(frozen=True)
class OutboundMessage:
    """One rendered message, ready for a sender (never opened by this build)."""

    campaign_slug: str
    campaign_name: str
    recipient_name: str
    recipient_email: str
    template_file: str
    subject: str
    html: str
    text: str
    claim_key: str


@dataclass(frozen=True)
class SendResult:
    """What a sender reports back.  ``status`` is the only field the worker reads."""

    status: str = "sent"
    message_id: str = ""
    reason: str = ""


class Sender(Protocol):
    """The injected send path.  ``status`` is ``sent``/``bounce``/``complaint``."""

    provider: str

    def send(self, message: OutboundMessage) -> SendResult: ...


class DbLedger:
    """The worker's only writes: claims, results, suppressions and runs.

    It is a thin adapter over the committed repositories so a test can swap it
    for an in-memory ledger and run the whole worker without a database.
    """

    def __init__(self, db: Any = None) -> None:
        self._db = db

    def database(self) -> Any:
        if self._db is not None:
            return self._db
        from sgc.db import get_db

        return get_db()

    def claim(self, key: str, payload: dict[str, Any]) -> Any:
        return claim(self.database(), key, payload)

    def is_claimed(self, key: str) -> bool:
        return is_claimed(self.database(), key)

    def claimed_keys(self, campaign_slug: str) -> set[str]:
        """Every claim key already written for the campaign, in one query."""
        return set(
            self.database()["outreach"].distinct(
                "event_key", {"campaign_slug": campaign_slug}
            )
        )

    def last_sent_at(self, campaign_slug: str) -> Optional[datetime]:
        """The last attempt's time, whatever its outcome.

        Pacing is per attempt: a bounce still consumes its interval slot, so a
        run that hits a bad address does not immediately hammer the next one.
        """
        from sgc.repo import outreach

        events = outreach.events(campaign_slug, limit=1)
        return events[0].get("at") if events else None

    def mark_sent(
        self,
        key: str,
        *,
        message_id: str,
        provider: str,
        duration_s: float,
        at: Optional[datetime] = None,
    ) -> None:
        from sgc.repo import outreach

        outreach.mark_event(
            key,
            status="sent",
            at=at or utcnow(),
            message={"provider": provider, "message_id": message_id},
            meta={"duration_s": round(duration_s, 3)},
        )

    def mark_bounced(
        self,
        key: str,
        *,
        reason: str,
        provider: str,
        at: Optional[datetime] = None,
    ) -> None:
        from sgc.repo import outreach

        outreach.mark_event(
            key,
            status="bounced",
            at=at or utcnow(),
            message={"provider": provider},
            meta={"reason": reason[:500]},
        )

    def mark_failed(
        self,
        key: str,
        *,
        reason: str,
        provider: str,
        at: Optional[datetime] = None,
    ) -> None:
        from sgc.repo import outreach

        outreach.mark_event(
            key,
            status="failed",
            at=at or utcnow(),
            message={"provider": provider},
            meta={"reason": reason[:500]},
        )

    def suppress(self, email: str, *, reason: str, detail: str, campaign_slug: str) -> None:
        from sgc.repo import suppressions

        suppressions.suppress(
            email,
            reason,
            detail=detail[:500] if detail else None,
            source="worker",
            campaign_slug=campaign_slug,
        )

    def start_run(self, params: dict[str, Any]) -> Any:
        from sgc.repo import runs

        return runs.start_run(pipeline.WORKER_RUN_KIND, params)

    def finish_run(self, run_id: Any, status: str, counts: dict[str, Any]) -> None:
        from sgc.repo import runs

        runs.finish_run(run_id, status, counts=counts)


class Worker:
    """One campaign's next message, one click of the loop at a time.

    *store* is the ``CampaignStore`` surface the worker needs: ``due_campaigns``,
    ``audience``, ``render_message`` and ``set_state``.  *ledger* defaults to
    :class:`DbLedger`; tests pass a fake.  ``dry_run=True`` renders and reports
    but writes nothing at all — no claim, no run row, no send.
    """

    def __init__(
        self,
        store: Any,
        sender: Optional[Sender] = None,
        *,
        ledger: Any = None,
        db: Any = None,
        dry_run: bool = False,
    ) -> None:
        self.store = store
        self.sender = sender
        self.ledger = ledger if ledger is not None else DbLedger(db)
        self.dry_run = dry_run

    # -- one pass ---------------------------------------------------------

    def run_pass(self, *, now: Optional[datetime] = None) -> dict[str, Any]:
        """Claim, render and (with a sender) send at most one message.

        Returns ``{"sent", "skipped", "failed", "campaign", "recipient",
        "error", "would_send"}``.  A normal pass writes exactly one ``runs`` row;
        a dry run writes none.
        """
        started = now or datetime.now(timezone.utc)
        pass_started = time_module.monotonic()
        result: dict[str, Any] = {
            "sent": 0,
            "skipped": 0,
            "failed": 0,
            "campaign": "",
            "recipient": "",
            "error": "",
            "would_send": [],
        }
        if not self.dry_run and self.sender is None:
            raise SenderError(
                "This worker has no sender. Sending is a human action in this "
                "build; run with --dry-run to see what would send."
            )
        run_id = None
        try:
            campaigns = self.store.due_campaigns(started)
            if not self.dry_run:
                first_slug = str(campaigns[0].get("slug") or "") if campaigns else ""
                run_id = self.ledger.start_run({"by": "worker", "slug": first_slug})
            if not campaigns:
                result["skipped"] = 1
            for campaign in campaigns:
                slug = str(campaign.get("slug") or "")
                last_sent = self.ledger.last_sent_at(slug)
                if not pipeline.send_due(campaign, started, after=last_sent):
                    result["skipped"] += 1
                    continue
                audience = self.store.audience(slug)
                claimed = self.ledger.claimed_keys(slug)
                recipient = self._next_recipient(
                    slug, audience.get("rows") or [], claimed
                )
                if recipient is None:
                    if not self.dry_run:
                        self.store.set_state(slug, "sent")
                    result["campaign"] = slug
                    result["skipped"] += 1
                    break
                key = claim_key(slug, recipient.get("kind"), recipient.get("id"))
                message = self.store.render_message(slug, recipient)
                if self.dry_run:
                    result["would_send"].append(
                        {
                            "campaign": str(campaign.get("name") or slug),
                            "slug": slug,
                            "state": pipeline.current_state(campaign),
                            "to_name": str(recipient.get("name") or ""),
                            "to_email": str(recipient.get("email") or ""),
                            "subject": message.get("subject", ""),
                            "bytes": len(str(message.get("html") or "").encode("utf-8")),
                            "template_file": message.get("template_file", ""),
                        }
                    )
                    result["campaign"] = slug
                    result["recipient"] = str(recipient.get("email") or "")
                    continue
                claim_id = self.ledger.claim(
                    key, self._claim_payload(campaign, recipient, message, started)
                )
                if claim_id is None:
                    # Another worker won the race; the next pass sees it claimed.
                    result["skipped"] += 1
                    continue
                if pipeline.current_state(campaign) == "queued":
                    self.store.set_state(slug, "sending")
                outcome = self._send(key, message, recipient, campaign, started)
                result[outcome] += 1
                result["campaign"] = slug
                result["recipient"] = str(recipient.get("email") or "")
                result["interval_seconds"] = _int(
                    (campaign.get("delivery") or {}).get("interval_seconds"),
                    pipeline.DEFAULT_INTERVAL,
                )
                if self._next_recipient(
                    slug, audience.get("rows") or [], claimed | {key}
                ) is None:
                    # The last unclaimed recipient just got its outcome; the
                    # campaign is complete without another empty pass.
                    self.store.set_state(slug, "sent")
                result["would_send"].append(
                    {
                        "campaign": str(campaign.get("name") or slug),
                        "slug": slug,
                        "to_name": str(recipient.get("name") or ""),
                        "to_email": str(recipient.get("email") or ""),
                        "subject": message.get("subject", ""),
                    }
                )
                break
        except Exception as exc:  # never leave a running run row behind
            result["error"] = str(exc)
            result["failed"] += 1
            if run_id is not None:
                self.ledger.finish_run(run_id, "failed", self._counts(result, pass_started))
            return result
        if run_id is not None:
            status = "partial" if result["failed"] else "ok"
            self.ledger.finish_run(run_id, status, self._counts(result, pass_started))
        return result

    # -- helpers ----------------------------------------------------------

    def _next_recipient(
        self,
        slug: str,
        rows: Sequence[dict[str, Any]],
        claimed: set[str],
    ) -> Optional[dict[str, Any]]:
        """The first row Tab 1 would send to and no worker has claimed."""
        for row in rows:
            if not isinstance(row, dict) or row.get("skip"):
                continue
            if not str(row.get("email") or "").strip():
                continue
            key = claim_key(slug, row.get("kind"), row.get("id"))
            if key in claimed:
                continue
            return row
        return None

    def _claim_payload(
        self,
        campaign: dict[str, Any],
        recipient: dict[str, Any],
        message: dict[str, Any],
        started: datetime,
    ) -> dict[str, Any]:
        kind = str(recipient.get("kind") or "")
        identifier = recipient.get("id")
        oid = as_object_id(identifier) if isinstance(identifier, (ObjectId, str)) else None
        provider = str(getattr(self.sender, "provider", "none") or "none")
        return {
            "campaign_slug": str(campaign.get("slug") or ""),
            "channel": "email",
            "status": "queued",
            "at": started,
            "actor": "worker",
            "org_id": oid if kind == "org" else None,
            "person_id": oid if kind == "person" else None,
            "org_kind": kind,
            "recipient": {
                "name": str(recipient.get("name") or ""),
                "email": str(recipient.get("email") or ""),
                "email_normalized": str(
                    recipient.get("email_normalized") or recipient.get("email") or ""
                ).lower(),
            },
            "template": {
                "id": str(message.get("template_id") or ""),
                "subject": str(message.get("subject") or ""),
                "template_file": str(message.get("template_file") or ""),
            },
            "message": {"provider": provider},
            "meta": {"worker": "app.worker"},
        }

    def _send(
        self,
        key: str,
        message: dict[str, Any],
        recipient: dict[str, Any],
        campaign: dict[str, Any],
        now: datetime,
    ) -> str:
        """Hand one message to the sender and record its outcome."""
        outbound = OutboundMessage(
            campaign_slug=str(campaign.get("slug") or ""),
            campaign_name=str(campaign.get("name") or ""),
            recipient_name=str(recipient.get("name") or ""),
            recipient_email=str(recipient.get("email") or ""),
            template_file=str(message.get("template_file") or ""),
            subject=str(message.get("subject") or ""),
            html=str(message.get("html") or ""),
            text=str(message.get("text") or ""),
            claim_key=key,
        )
        provider = str(getattr(self.sender, "provider", "none") or "none")
        started_send = time_module.monotonic()
        try:
            outcome = self.sender.send(outbound)  # type: ignore[union-attr]
        except SenderError as exc:
            self.ledger.mark_failed(
                key, reason=str(exc), provider=provider, at=now
            )
            return "failed"
        except Exception as exc:  # a sender bug must not break the run row
            self.ledger.mark_failed(
                key, reason=f"sender error: {exc}", provider=provider, at=now
            )
            return "failed"
        status = str(getattr(outcome, "status", "failed") or "failed").lower()
        message_id = str(getattr(outcome, "message_id", "") or "")
        reason = str(getattr(outcome, "reason", "") or "")
        elapsed = max(0.0, time_module.monotonic() - started_send)
        if status == "sent":
            self.ledger.mark_sent(
                key,
                message_id=message_id,
                provider=provider,
                duration_s=elapsed,
                at=now,
            )
            return "sent"
        if status in ("bounce", "bounced", "complaint", "spam_complaint"):
            suppression_reason = "complaint" if "complaint" in status else "bounce"
            email = str(recipient.get("email") or "")
            if email:
                self.ledger.suppress(
                    email,
                    reason=suppression_reason,
                    detail=reason or status,
                    campaign_slug=str(campaign.get("slug") or ""),
                )
            self.ledger.mark_bounced(
                key, reason=reason or status, provider=provider, at=now
            )
            return "failed"
        self.ledger.mark_failed(
            key, reason=reason or status, provider=provider, at=now
        )
        return "failed"

    @staticmethod
    def _counts(result: dict[str, Any], started: float) -> dict[str, Any]:
        duration = time_module.monotonic() - started
        return {
            "sent": int(result.get("sent", 0)),
            "skipped": int(result.get("skipped", 0)),
            "failed": int(result.get("failed", 0)),
            "duration_s": round(max(0.0, duration), 3),
        }


# ---------------------------------------------------------------------------
# The loop and the command line
# ---------------------------------------------------------------------------


def run_forever(
    sender: Sender,
    store: Any = None,
    *,
    poll: float = DEFAULT_POLL_SECONDS,
    sleep: Callable[[float], None] = time_module.sleep,
    clock: Optional[Callable[[], datetime]] = None,
) -> None:
    """The worker loop: one pass, then sleep the campaign's own interval.

    It is not reachable from this build's command line (which refuses to send);
    a future deliberate wiring passes a real sender here.  While nothing is due,
    it checks every *poll* seconds, exactly as PRD 46 describes.
    """
    from app.campaign_stores import CampaignStore

    worker = Worker(store if store is not None else CampaignStore(), sender)
    while True:
        result = worker.run_pass(now=clock() if clock is not None else None)
        worked = bool(result.get("sent") or result.get("failed"))
        sleep(result.get("interval_seconds") or poll if worked else poll)


def format_dry_run(result: dict[str, Any], when: Optional[datetime] = None) -> str:
    """The plain report ``python -m app.worker --once --dry-run`` prints."""
    stamp = (when or datetime.now(timezone.utc)).astimezone().strftime(
        "%Y-%m-%d %H:%M:%S %Z"
    )
    lines = [f"worker dry run · {stamp}"]
    would = result.get("would_send") or []
    if not would:
        if result.get("error"):
            lines.append(f"could not build a pass: {result['error']}")
        else:
            lines.append("No campaign is due right now; nothing would send.")
        return "\n".join(lines)
    for item in would:
        lines.append(
            f"campaign {item['campaign']} ({item['slug']}) · state {item.get('state', '')}"
        )
        lines.append(
            f"would send 1 message to {item['to_name']} <{item['to_email']}>"
        )
        lines.append(f"  subject: {item['subject'] or '(no subject)'}")
        lines.append(
            f"  template: {item['template_file'] or '(none)'} · {item['bytes']} bytes"
        )
    lines.append("nothing was claimed, nothing was recorded and nothing was sent.")
    return "\n".join(lines)


def write_heartbeat(*, now: Optional[datetime] = None) -> Any:
    """Write one finished ``runs`` row so "is the worker alive" is a query.

    PRD 56: the row carries ``kind=worker.heartbeat`` and ``status=ok``; it
    proves the loop reached the top of the minute, nothing else.  Nothing is
    claimed, rendered or sent here, and a database that is down is the caller's
    problem — :func:`heartbeat_forever` reports it and keeps the loop alive.
    """
    from sgc.repo import runs as runs_repo

    return runs_repo.record_heartbeat(
        now, {"worker": "app.worker", "pid": os.getpid()}
    )


def heartbeat_forever(
    *,
    interval: float = HEARTBEAT_SECONDS,
    beat: Callable[..., Any] = write_heartbeat,
    sleep: Callable[[float], None] = time_module.sleep,
    clock: Optional[Callable[[], datetime]] = None,
) -> None:
    """Beat once, sleep, repeat — until the process is stopped.

    This is the loop ``deploy/sgc-worker.service`` runs in this build.  A failed
    write (Mongo down) is printed and retried on the next beat: the doctor
    reports the worker as `warn` while the database is unreachable precisely
    because the loop is still there trying.
    """
    while True:
        try:
            beat(now=clock() if clock is not None else None)
        except Exception as exc:  # a database blink must not kill the loop
            print(f"worker heartbeat failed: {exc}", file=sys.stderr, flush=True)
        sleep(interval)


def main(argv: Optional[Sequence[str]] = None) -> int:
    """``--once --dry-run`` reports; ``--heartbeat`` beats; sending still refuses."""
    parser = argparse.ArgumentParser(
        prog="python -m app.worker",
        description=(
            "Campaign worker. This build never sends: use --dry-run to see what "
            "a configured sender would be handed, or --heartbeat for the "
            "liveness loop the systemd unit runs."
        ),
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="run one pass and exit (default: loop every 5 s)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="render and report; write nothing and send nothing",
    )
    parser.add_argument(
        "--heartbeat",
        action="store_true",
        help=(
            "liveness only: one runs row a minute, nothing claimed, rendered "
            "or sent (this is what deploy/sgc-worker.service runs)"
        ),
    )
    parser.add_argument(
        "--poll",
        type=float,
        default=DEFAULT_POLL_SECONDS,
        help=f"seconds between idle checks (default {DEFAULT_POLL_SECONDS:g})",
    )
    args = parser.parse_args(argv)

    if args.heartbeat:
        if args.once:
            write_heartbeat()
            print(f"heartbeat written: {HEARTBEAT_KIND}")
            return 0
        print(
            f"worker heartbeat loop: one {HEARTBEAT_KIND} row every "
            f"{HEARTBEAT_SECONDS:g}s; this process never claims, renders or sends."
        )
        heartbeat_forever()
        return 0

    if not args.dry_run:
        print(
            "Refusing to send: this console has no mailer and sending is a human "
            "action. Run with --dry-run to see what would be sent, or with "
            "--heartbeat for the liveness loop the systemd unit runs.",
            file=sys.stderr,
        )
        return 2

    from app.campaign_stores import CampaignStore

    worker = Worker(CampaignStore(), sender=None, dry_run=True)
    try:
        result = worker.run_pass()
    except SenderError as exc:  # pragma: no cover - dry_run never raises this
        print(str(exc), file=sys.stderr)
        return 2
    print(format_dry_run(result))
    return 0


if __name__ == "__main__":  # pragma: no cover - exercised through main()
    raise SystemExit(main())
