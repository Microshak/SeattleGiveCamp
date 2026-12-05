"""Small shared layer for the volunteer campaign scripts (PRD 27).

Everything goes through :mod:`sgc.repo`; no script in this package may import
No Sheets client.  ``copy`` lives in MongoDB and ``.md`` files are optional exports.
"""

from __future__ import annotations

import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

PROJECT_ROOT = Path(__file__).resolve().parent
REPO_ROOT = PROJECT_ROOT.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from sgc.repo import campaigns, channels, runs  # noqa: E402
from sgc.repo._util import utcnow  # noqa: E402

CAMPAIGN = "volunteer-channels-2026"
OUTREACH_DIR = PROJECT_ROOT / "outreach"
MD_LINK = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")
TITLE_RE = re.compile(r"## Title\s*\n(.*?)(?=\n## |\Z)", re.DOTALL)
BODY_RE = re.compile(r"## Body\s*\n(.*?)(?=\n## |\Z)", re.DOTALL)


def now() -> datetime:
    return datetime.now(timezone.utc)


def signup_url() -> str:
    campaign = campaigns.get_campaign(CAMPAIGN) or {}
    return campaign.get("signup_url") or "https://givebutter.com/WlAKAi"


def campaign() -> dict[str, Any]:
    return campaigns.get_campaign(CAMPAIGN) or {}


def plain_text(copy: str) -> str:
    return MD_LINK.sub(r"\2", copy or "").strip()


def channel(channel_id: str) -> Optional[dict[str, Any]]:
    return channels.get_channel(channel_id)


def channel_list(status: Optional[str] = None, platform: Optional[str] = None) -> list[dict[str, Any]]:
    found = channels.list_channels(CAMPAIGN, status=status)
    if platform:
        found = [item for item in found if item.get("platform") == platform]
    return found


def next_channel(platform: Optional[str] = None, only_channel: Optional[str] = None) -> Optional[dict[str, Any]]:
    if only_channel:
        item = channels.get_channel(only_channel)
        if item and item.get("status") == "drafted" and item.get("platform") == (platform or item.get("platform")):
            return item
        return None
    return channels.next_channel(CAMPAIGN, platform)


def claim_next(platform: Optional[str] = None, only_channel: Optional[str] = None) -> Optional[dict[str, Any]]:
    """Atomically claim the next drafted channel (or claim one specific id)."""
    if only_channel:
        item = next_channel(platform, only_channel)
        if item:
            channels.set_status(item["channel_id"], "sent", posted_at=now(), by="autopilot")
            return channels.get_channel(only_channel)
        return None
    return channels.claim_next(CAMPAIGN, platform)


def rollback(channel_id: str, reason: str) -> None:
    channels.set_status(channel_id, "drafted", skip_reason=reason[:500], by="autopilot",
                        note=f"autopilot failed: {reason[:400]}")


def set_status(channel_id: str, status: str, *, posted_at: Optional[datetime] = None,
               skip_reason: Optional[str] = None, note: Optional[str] = None) -> bool:
    return channels.set_status(channel_id, status, posted_at=posted_at, skip_reason=skip_reason,
                               by="autopilot", note=note)


def set_copy(channel_id: str, text: str, **meta: Any) -> bool:
    return channels.set_copy(channel_id, text, **meta)


def update_fields(channel_id: str, **fields: Any) -> bool:
    """Update non-contract fields (target_url, notes text) for a channel."""
    from sgc.db import get_db

    values = {key: value for key, value in fields.items() if value is not None}
    if not values:
        return False
    values["updated_at"] = now()
    result = get_db()["channels"].update_one({"channel_id": channel_id}, {"$set": values})
    return result.matched_count == 1


def title_body(item: dict[str, Any]) -> tuple[str, str]:
    copy = item.get("copy") or {}
    title = (copy.get("title") or "").strip()
    body = (copy.get("body") or "").strip()
    text = copy.get("text") or ""
    if not title:
        match = TITLE_RE.search(text)
        if match:
            title = match.group(1).strip()
    if not body:
        match = BODY_RE.search(text)
        if match:
            body = match.group(1).strip()
    return title, body


def _parse_md(path: Path) -> tuple[str, str]:
    text = path.read_text(encoding="utf-8")
    title = TITLE_RE.search(text)
    body = BODY_RE.search(text)
    return (
        title.group(1).strip() if title else "",
        body.group(1).strip() if body else "",
    )


def seed_copy_from_md() -> int:
    """One-time import of existing .md copy into ``channels.copy`` (never overwrites)."""
    updated = 0
    for item in channel_list():
        copy = item.get("copy") or {}
        title = (copy.get("title") or "").strip()
        body = (copy.get("body") or "").strip()
        if title and body:
            continue
        path = OUTREACH_DIR / f"{item['channel_id']}.md"
        if not path.exists():
            continue
        md_title, md_body = _parse_md(path)
        if not md_title and not md_body:
            continue
        text = copy.get("text") or md_body
        set_copy(
            item["channel_id"],
            text,
            title=md_title or title,
            body=md_body or body,
            format="markdown",
            source_file=str(path.relative_to(REPO_ROOT)),
        )
        updated += 1
    return updated


def export_md(item: dict[str, Any], out_dir: Optional[Path] = None) -> Path:
    """Write one channel's Mongo copy to a markdown review file."""
    directory = Path(out_dir) if out_dir else OUTREACH_DIR
    directory.mkdir(parents=True, exist_ok=True)
    title, body = title_body(item)
    copy = item.get("copy") or {}
    text = copy.get("text") or body
    path = directory / f"{item['channel_id']}.md"
    path.write_text(
        f"# {item.get('name', item['channel_id'])}\n\n"
        f"Channel: `{item['channel_id']}` | Platform: `{item.get('platform', '')}`\n\n"
        f"Tracked link: {item.get('tracked_link', '')}\n\n---\n\n{text}\n",
        encoding="utf-8",
    )
    return path


def interval_elapsed(kind: str, hours: float) -> bool:
    last = runs.last_run(kind)
    if not last or not last.get("finished_at"):
        return True
    finished = last["finished_at"]
    if finished.tzinfo is None:
        finished = finished.replace(tzinfo=timezone.utc)
    return (now() - finished).total_seconds() / 3600 >= hours


def start_run(kind: str, params: Optional[dict[str, Any]] = None):
    return runs.start_run(kind, params or {})


def finish_run(run_id, status: str, counts: Optional[dict[str, Any]] = None, error: Optional[str] = None) -> None:
    runs.finish_run(run_id, status, counts or {}, error)


def add_note(channel_id: str, text: str, by: str = "autopilot") -> bool:
    from sgc.db import get_db

    result = get_db()["channels"].update_one(
        {"channel_id": channel_id},
        {"$push": {"notes": {"text": text, "at": now(), "by": by}}, "$set": {"updated_at": now()}},
    )
    return result.matched_count == 1
