"""PRD 27 channel registry, queue and copy export tests (live sgc_test)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from sgc.repo import channels
from volunteer_campaign import _db


def _seed(channel_id, priority, status="drafted", platform="meetup", copy="hello"):
    channels.upsert_seed(
        {
            "channel_id": channel_id,
            "campaign_slug": _db.CAMPAIGN,
            "name": channel_id,
            "platform": platform,
            "target_url": "https://www.meetup.com/example/",
            "tracked_link": "https://givebutter.com/WlAKAi?utm_source=x",
            "copy": {"text": copy},
            "status": status,
            "priority": priority,
        }
    )


def test_seed_twice_keeps_priority_and_link(test_db):
    _seed("meetup-a", 2)
    _seed("meetup-b", 1)
    before = channels.get_channel("meetup-a")["tracked_link"]
    _seed("meetup-a", 2)
    assert channels.get_channel("meetup-a")["tracked_link"] == before
    assert sorted(item["priority"] for item in _db.channel_list()) == [1, 2]


def test_next_channel_order_and_atomic_claim(test_db):
    _seed("meetup-second", 2)
    _seed("meetup-first", 1)
    assert _db.next_channel("meetup")["channel_id"] == "meetup-first"
    first = _db.claim_next("meetup")
    second = _db.claim_next("meetup")
    assert first["channel_id"] == "meetup-first"
    assert second["channel_id"] == "meetup-second"
    assert _db.claim_next("meetup") is None


def test_failed_claim_rolls_back_and_is_claimable(test_db):
    _seed("meetup-rollback", 1)
    claimed = _db.claim_next("meetup")
    assert claimed["channel_id"] == "meetup-rollback"
    _db.rollback("meetup-rollback", "browser failed")
    item = channels.get_channel("meetup-rollback")
    assert item["status"] == "drafted"
    assert "browser failed" in item["skip_reason"]
    assert _db.claim_next("meetup")["channel_id"] == "meetup-rollback"


def test_title_body_export(test_db, tmp_path):
    channels.upsert_seed(
        {
            "channel_id": "reddit-test",
            "campaign_slug": _db.CAMPAIGN,
            "name": "r/Test",
            "platform": "reddit",
            "target_url": "https://www.reddit.com/r/Test/",
            "tracked_link": "https://givebutter.com/WlAKAi",
            "copy": {"text": "body text", "title": "a title", "body": "a body"},
            "status": "drafted",
            "priority": 1,
        }
    )
    item = channels.get_channel("reddit-test")
    title, body = _db.title_body(item)
    assert (title, body) == ("a title", "a body")
    path = _db.export_md(item, tmp_path)
    assert path.exists()
    assert "body text" in path.read_text()


def test_no_legacy_sheet_client_in_campaign_package():
    code = (
        "import sys; sys.path.insert(0, r'%s');"
        "import volunteer_campaign._db, volunteer_campaign.link_generator,"
        " volunteer_campaign.copy_generator, volunteer_campaign.report_extract;"
        "assert ('gs' + 'pread') not in sys.modules, 'legacy client imported'"
    ) % str(Path(__file__).resolve().parents[1])
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
