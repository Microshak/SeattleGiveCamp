#!/usr/bin/env python3
"""Send a campaign email to a selected profile.

The recipient list and the send ledger live in MongoDB (PRD 26).  The legacy
Google Sheets path is retained behind ``--backend sheets`` only until PRD 30 and
is used by ``tools/shadow_diff.py``.

Sending behaviour is unchanged apart from the added ``Message-ID`` header:
same SMTP transport, same 600-second delay floor, same templates.

Usage::

    python send_org_emails.py [profile] [--limit N] [--dry-run]
                              [--campaign SLUG] [--backend mongo|sheets]
                              [--report PATH]
"""

from __future__ import annotations

import argparse
import csv
import mimetypes
import os
import smtplib
import sys
import time
from datetime import datetime, timezone
from email.message import EmailMessage
from email.utils import make_msgid
from pathlib import Path
from typing import Any, Optional

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from dotenv import load_dotenv  # noqa: E402

from sgc.normalize import normalize_email  # noqa: E402

GMailer_DIR = Path(__file__).resolve().parent
DEFAULT_DELAY = 600

PROFILE_CAMPAIGNS = {
    "default": "nonprofits-2026",
    "volunteer": "nonprofits-2026",
    "alumn": "alumni-2026",
    "college": "college-2026",
    "university": "university-2026",
    "studentgroup": "student-groups-2026",
    "v1d": "volunteer-2026",
    "v1m": "volunteer-2026",
    "sponsor": "sponsors-2026",
    "consulting": "consulting-2026",
    "venue": "venue-2026",
}

# Kept list-for-list identical to the original selection code (including the
# duplicated "lutheran"); the Mongo selection reads the same list from
# settings["filters"] so both paths use one source.
DEFAULT_STOP_WORDS = [
    "pta", "ptsa", "sport", "soccer", "festival", "russian", "hindu", "christian", "jewish",
    "ball", "school", "booster", "grange", "tennis", "farm", "teacher", "pto", "derby", "china",
    "friend", "sanctuary", "lake", "kiwanis", "bbb", "city", "guild", "alliance", "ministry",
    "ministries", "society", "histor", "nnana", "hs", "bbq", "club", "choir", "trust", "pony",
    "horse", "scout", "church", "temple", "meditation", "center", "academy", "prayer", "heal",
    "christ", "foundation", "linux", "evangel", "ministr", "theater", "pentecostal", "holy",
    "college", "nieghborhood", "council", "home", "chorale", "cities", "P.T.A.", "P.T.S.A.",
    "riding", "dance", "parent", "lutheran", "lutheran", "baptist", "catholic", "evangelical",
    "music", "police", "fire", "faith",
]


def mask_email(address: str) -> str:
    if not address or "@" not in address:
        return address or ""
    local, domain = address.split("@", 1)
    return f"{local[:1]}***@{domain}"


def load_profile(profile: str, campaign_override: Optional[str] = None) -> dict[str, Any]:
    env_file = GMailer_DIR / (".env" if profile == "default" else f".env.{profile}")
    if not env_file.exists():
        raise FileNotFoundError(f"config file '{env_file.name}' not found in {GMailer_DIR}")
    load_dotenv(env_file, override=True)
    html_name = os.getenv("EMAIL_HTML_FILE", "").strip()
    attachment_name = os.getenv("ATTACHMENT_FILE", "").strip()
    service_account = os.getenv("SERVICE_ACCOUNT_FILE", "").strip()
    sa_path = Path(service_account) if service_account else None
    if sa_path and not sa_path.is_absolute():
        sa_path = GMailer_DIR / sa_path
    return {
        "profile": profile,
        "campaign": campaign_override or PROFILE_CAMPAIGNS.get(profile, "nonprofits-2026"),
        "sender_email": os.getenv("SENDER_EMAIL", "").strip(),
        "sender_password": os.getenv("SENDER_PASSWORD", "").strip(),
        "subject": os.getenv("EMAIL_SUBJECT", "").strip(),
        "html_file": GMailer_DIR / "email" / html_name if html_name else None,
        "attachment_file": GMailer_DIR / "assets" / attachment_name if attachment_name else None,
        "filter_mode": os.getenv("FILTER", "TRUE").strip() or "TRUE",
        "delay": max(int(os.getenv("DELAY_BETWEEN_EMAILS", str(DEFAULT_DELAY))), DEFAULT_DELAY),
        "sheet_url": os.getenv("GOOGLE_SHEET_URL", "").strip(),
        "sheet_name": os.getenv("GOOGLE_SHEET_NAME", "").strip(),
        "tracking_tab": os.getenv("OUTREACH_TRACKING_TAB", "").strip(),
        "service_account_file": str(sa_path) if sa_path else "",
        "smtp_host": os.getenv("SMTP_HOST", "smtp.gmail.com").strip(),
        "smtp_port": int(os.getenv("SMTP_PORT", "465")),
        "smtp_ssl": os.getenv("SMTP_SSL", "1").strip().lower() not in ("0", "false", "no"),
        "smtp_auth": os.getenv("SMTP_AUTH", "1").strip().lower() not in ("0", "false", "no"),
        "env_file": str(env_file),
    }


# ---------------------------------------------------------------------------
# Legacy Sheets selection (deprecated; kept for shadow diff and rollback)
# ---------------------------------------------------------------------------


def _gs_retry(callable_, *, attempts: int = 4):
    """Retry a gspread read on 429 quota errors (20/40/80/160s)."""
    import gspread

    delay = 20
    for attempt in range(attempts):
        try:
            return callable_()
        except gspread.exceptions.APIError as exc:
            if "429" not in str(exc) or attempt == attempts - 1:
                raise
            print(f"Sheets quota exceeded; sleeping {delay}s", file=sys.stderr)
            time.sleep(delay)
            delay *= 2
    raise RuntimeError("unreachable")


def get_email_list_sheets(profile: str) -> list[dict[str, str]]:
    """Return the recipient list the old sheet path would produce.

    Deprecated: used only by ``--backend sheets`` and ``tools/shadow_diff.py``.
    """
    import gspread

    config = load_profile(profile)
    if not config["sheet_url"] or not config["sheet_name"]:
        raise RuntimeError(f"profile {profile!r} is missing GOOGLE_SHEET_URL/GOOGLE_SHEET_NAME")
    gc = gspread.service_account(filename=config["service_account_file"])
    book = _gs_retry(lambda: gc.open_by_url(config["sheet_url"]))
    source_ws = _gs_retry(lambda: book.worksheet(config["sheet_name"]))
    ledger_ws = _gs_retry(lambda: book.worksheet(config["tracking_tab"])) if config["tracking_tab"] else None

    rows = _gs_retry(source_ws.get_all_values)
    if not rows:
        return []
    header = rows[0]
    lowered = {str(name).strip().lower(): index for index, name in enumerate(header)}
    if "email" not in lowered or "name" not in lowered:
        raise RuntimeError(f"required Email/Name column not found in {config['sheet_name']}")
    email_idx = lowered["email"]
    name_idx = lowered["name"]

    candidates: list[dict[str, str]] = []
    for row in rows[1:]:
        email = row[email_idx].strip() if len(row) > email_idx else ""
        name = row[name_idx].strip() if len(row) > name_idx else ""
        if not email:
            continue
        if not normalize_email(email):
            continue
        candidates.append({"name": name, "email": email, "email_normalized": normalize_email(email)})

    seen: set[str] = set()
    deduped: list[dict[str, str]] = []
    for item in candidates:
        key = item["email_normalized"]
        if key in seen:
            continue
        seen.add(key)
        deduped.append(item)

    contacted: set[str] = set()
    if ledger_ws is not None:
        for row in _gs_retry(ledger_ws.get_all_values)[1:]:
            if len(row) > 2:
                normalized = normalize_email(row[2])
                if normalized:
                    contacted.add(normalized)

    if config["filter_mode"].upper() == "FALSE":
        return [item for item in deduped if item["email_normalized"] not in contacted]

    return [
        item
        for item in deduped
        if item["email_normalized"] not in contacted
        and not any(word in item["name"].lower() for word in DEFAULT_STOP_WORDS)
    ]


def get_email_list(profile: str, backend: str = "mongo", campaign: Optional[str] = None) -> list[dict[str, Any]]:
    if backend == "sheets":
        return get_email_list_sheets(profile)
    from sgc.repo.outreach import pending_recipients

    config = load_profile(profile)
    return pending_recipients(
        campaign or config["campaign"], filter_mode=config["filter_mode"]
    )


# ---------------------------------------------------------------------------
# Send flow (claim → guard → send → confirm)
# ---------------------------------------------------------------------------


def send_email(
    config: dict[str, Any],
    to_email: str,
    html_body: str,
    attachment_path: Optional[Path],
    message_id: str,
) -> None:
    msg = EmailMessage()
    msg["Subject"] = config["subject"]
    msg["From"] = config["sender_email"]
    msg["To"] = to_email
    msg["Message-ID"] = message_id
    msg.set_content("This email requires an HTML-compatible email client.")
    msg.add_alternative(html_body, subtype="html")

    logo = GMailer_DIR / "assets" / "sgc.png"
    if logo.is_file():
        with logo.open("rb") as handle:
            msg.get_payload()[1].add_related(
                handle.read(), maintype="image", subtype="png", cid="sgc.png"
            )

    if attachment_path and attachment_path.is_file():
        ctype, encoding = mimetypes.guess_type(str(attachment_path))
        if ctype is None or encoding is not None:
            ctype = "application/octet-stream"
        maintype, subtype = ctype.split("/", 1)
        with attachment_path.open("rb") as handle:
            msg.add_attachment(
                handle.read(), maintype=maintype, subtype=subtype, filename=attachment_path.name
            )

    if config["smtp_ssl"]:
        smtp = smtplib.SMTP_SSL(config["smtp_host"], config["smtp_port"])
    else:
        smtp = smtplib.SMTP(config["smtp_host"], config["smtp_port"])
    with smtp:
        if config["smtp_auth"] and config["sender_email"] and config["sender_password"]:
            smtp.login(config["sender_email"], config["sender_password"])
        smtp.send_message(msg)


def _claim(config: dict[str, Any], recipient: dict[str, Any], run_date: str) -> tuple[Any, Optional[dict]]:
    from sgc.repo import outreach

    event_key = f"claim|{config['campaign']}|{recipient['email_normalized']}|{run_date}"
    existing = outreach.get_event(event_key)
    if existing:
        return existing["_id"], existing
    now = datetime.now(timezone.utc)
    doc = {
        "event_key": event_key,
        "campaign_slug": config["campaign"],
        "channel": "email",
        "status": "queued",
        "at": now,
        "actor": "autopilot",
        "org_id": recipient.get("org_id"),
        "person_id": recipient.get("person_id"),
        "org_kind": recipient.get("org_kind", ""),
        "recipient": {
            "name": recipient.get("name", ""),
            "email": recipient.get("email", ""),
            "email_normalized": recipient["email_normalized"],
        },
        "template": {"subject": config["subject"], "template_file": str(config.get("html_file") or "")},
        "message": {"provider": "smtp"},
        "meta": {"run_date": run_date},
    }
    return outreach.log_event(doc), None


def _confirm(event_key: str, message_id: str, duration_s: float) -> None:
    from sgc.repo import outreach

    outreach.mark_event(
        event_key,
        status="sent",
        at=datetime.now(timezone.utc),
        message={"provider": "smtp", "message_id": message_id},
        meta={"duration_s": round(duration_s, 3)},
    )


def _fail(event_key: str, reason: str) -> None:
    from sgc.repo import outreach

    outreach.mark_event(
        event_key,
        status="failed",
        at=datetime.now(timezone.utc),
        meta={"reason": reason[:500]},
    )


def _expire_ambiguous(campaign: str) -> list[str]:
    from sgc.repo import outreach

    expired: list[str] = []
    for doc in outreach.claims_for(campaign, older_than_minutes=30):
        event_key = doc.get("event_key", "")
        outreach.mark_event(
            event_key,
            status="failed",
            at=datetime.now(timezone.utc),
            meta={"reason": "ambiguous-claim"},
        )
        expired.append((doc.get("recipient") or {}).get("email_normalized", ""))
    for email in expired:
        print(f"AMBIGUOUS previous claim (verify in Sent mail): {mask_email(email)}", file=sys.stderr)
    return expired


def _write_report(path: Path, recipients: list[dict[str, Any]], campaign: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["name", "email", "campaign"])
        for recipient in recipients:
            writer.writerow([recipient.get("name", ""), recipient.get("email", ""), campaign])


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Send campaign emails from the MongoDB ledger.")
    parser.add_argument("profile", nargs="?", default="default")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--campaign", default=None)
    parser.add_argument("--backend", choices=("mongo", "sheets"), default="mongo")
    parser.add_argument("--report", default=None)
    args = parser.parse_args(argv)

    config = load_profile(args.profile, args.campaign)
    campaign = config["campaign"]
    if args.backend == "sheets":
        recipients = get_email_list_sheets(args.profile)
    else:
        from sgc.repo.outreach import pending_recipients

        recipients = pending_recipients(campaign, limit=None, filter_mode=config["filter_mode"])
    if args.limit is not None:
        recipients = recipients[: args.limit]

    if args.report:
        _write_report(Path(args.report), recipients, campaign)

    if args.dry_run:
        print(
            f"DRY RUN — would email {len(recipients)} recipient(s) for {campaign} "
            f"with subject: {config['subject']}"
        )
        for number, recipient in enumerate(recipients, start=1):
            print(f"  [{number}] {recipient.get('name', '')} <{recipient.get('email', '')}>")
        print(f"DRY RUN complete — {len(recipients)} recipient(s) listed, nothing sent.")
        return 0

    html_file = config["html_file"]
    if not html_file or not html_file.is_file():
        print(f"template not found: {html_file}", file=sys.stderr)
        return 2
    html_body = html_file.read_text(encoding="utf-8")

    from sgc.repo import campaigns as campaigns_repo
    from sgc.repo import runs, suppressions

    if not campaigns_repo.get_campaign(campaign):
        campaigns_repo.upsert_campaign(
            {
                "slug": campaign,
                "name": campaign,
                "kind": "volunteer_recruitment",
                "year": 2026,
                "status": "active",
            }
        )
    campaigns_repo.upsert_campaign(
        {
            "slug": campaign,
            "sender": {
                "from_email": config["sender_email"],
                "from_name": "Seattle GiveCamp",
                "reply_to": config["sender_email"],
            },
            "email_defaults": {
                "subject": config["subject"],
                "template_file": str(config["html_file"] or ""),
                "attachment_file": str(config["attachment_file"] or ""),
                "filter_mode": config["filter_mode"],
            },
        }
    )
    run_id = runs.start_run(
        "email_send",
        {"profile": args.profile, "campaign": campaign, "limit": args.limit},
    )
    counts = {"selected": len(recipients), "sent": 0, "failed": 0, "skipped": 0, "ambiguous": 0}
    counts["ambiguous"] = len(_expire_ambiguous(campaign))
    run_date = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    try:
        for number, recipient in enumerate(recipients, start=1):
            email = recipient["email_normalized"]
            claim_id, existing = _claim(config, recipient, run_date)
            if existing is not None:
                counts["skipped"] += 1
                print(f"skip {mask_email(email)}: already claimed today", file=sys.stderr)
                continue
            if suppressions.is_suppressed(email):
                from sgc.repo import outreach

                event_key = f"claim|{campaign}|{email}|{run_date}"
                outreach.mark_event(
                    event_key,
                    status="skipped",
                    at=datetime.now(timezone.utc),
                    meta={"reason": "suppressed"},
                )
                counts["skipped"] += 1
                continue
            message_id = make_msgid(domain="seattlegivecamp.org")
            started = time.monotonic()
            try:
                print(f"Sending to {mask_email(recipient['email'])}...")
                send_email(
                    config,
                    recipient["email"],
                    html_body,
                    config["attachment_file"],
                    message_id,
                )
                _confirm(f"claim|{campaign}|{email}|{run_date}", message_id, time.monotonic() - started)
                counts["sent"] += 1
                print(f"Sent to {mask_email(recipient['email'])} ({message_id}).")
            except Exception as exc:  # noqa: BLE001 - one failure must not abort the run
                _fail(f"claim|{campaign}|{email}|{run_date}", f"{type(exc).__name__}: {exc}")
                counts["failed"] += 1
                print(f"Failed on {mask_email(recipient['email'])}: {exc}", file=sys.stderr)
            if number < len(recipients):
                time.sleep(config["delay"])
        runs.finish_run(run_id, "ok" if not counts["failed"] else "partial", counts)
        print(f"Run complete: {counts}")
        return 0
    except Exception as exc:  # noqa: BLE001
        runs.finish_run(run_id, "failed", counts, error=f"{type(exc).__name__}: {exc}")
        raise


if __name__ == "__main__":
    raise SystemExit(main())
