#!/usr/bin/env python3
"""Shadow diff: the old Sheets recipient set vs the Mongo recipient set.

Temporary by design (PRD 30 deletes this with the sheet code path).  It never
sends email and never writes to Mongo.

    python tools/shadow_diff.py --all
    python tools/shadow_diff.py --profile alumn

Exit 0 only when every profile is 0/0 or every difference is on the allow-list.
The allow-list is read from ``migration/shadow_allowlist.txt`` (gitignored: it
contains addresses) and, if present, ``tools/shadow_allowlist.txt``.
"""

from __future__ import annotations

import argparse
import csv
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(REPO_ROOT / ".env", override=False)

from GMailer.send_org_emails import (  # noqa: E402
    PROFILE_CAMPAIGNS,
    get_email_list_sheets,
    load_profile,
)
from sgc.repo.outreach import pending_recipients  # noqa: E402

ALLOWLIST_PATHS = (
    REPO_ROOT / "migration" / "shadow_allowlist.txt",
    REPO_ROOT / "tools" / "shadow_allowlist.txt",
)
VALID_REASONS = {"merged-duplicate", "bounce-deleted-row", "suppressed"}


def discover_profiles() -> list[str]:
    profiles = ["default"]
    for path in sorted((REPO_ROOT / "GMailer").glob(".env.*")):
        suffix = path.name[len(".env.") :]
        if suffix:
            profiles.append(suffix)
    return profiles


def load_allowlist() -> dict[str, str]:
    allowed: dict[str, str] = {}
    for path in ALLOWLIST_PATHS:
        if not path.exists():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            email, _, reason = line.partition(",")
            reason = reason.strip()
            if reason not in VALID_REASONS:
                raise SystemExit(f"invalid allow-list reason {reason!r} in {path}")
            allowed[email.strip().lower()] = reason
    return allowed


def diff_profile(profile: str, out_dir: Path, allowlist: dict[str, str]) -> dict:
    config = load_profile(profile)
    campaign = PROFILE_CAMPAIGNS.get(profile, "nonprofits-2026")
    sheets = {
        item["email_normalized"] for item in get_email_list_sheets(profile) if item.get("email_normalized")
    }
    mongo_items = pending_recipients(campaign, filter_mode=config["filter_mode"])
    mongo = {item["email_normalized"] for item in mongo_items if item.get("email_normalized")}
    sheet_only = sheets - mongo
    mongo_only = mongo - sheets
    rows = []
    unexplained = []
    for email in sorted(sheet_only):
        reason = allowlist.get(email, "")
        if not reason:
            unexplained.append(email)
        rows.append({"email": email, "in_sheets": 1, "in_mongo": 0, "reason": reason})
    for email in sorted(mongo_only):
        reason = allowlist.get(email, "")
        if not reason:
            unexplained.append(email)
        rows.append({"email": email, "in_sheets": 0, "in_mongo": 1, "reason": reason})

    out_dir.mkdir(parents=True, exist_ok=True)
    with (out_dir / f"{profile}.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["email", "in_sheets", "in_mongo", "reason"])
        writer.writeheader()
        writer.writerows(rows)
    return {
        "profile": profile,
        "campaign": campaign,
        "sheet_only": len(sheet_only),
        "mongo_only": len(mongo_only),
        "common": len(sheets & mongo),
        "unexplained": len(unexplained),
        "ok": not unexplained,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--all", action="store_true")
    group.add_argument("--profile")
    parser.add_argument("--out")
    args = parser.parse_args(argv)

    profiles = discover_profiles() if args.all else [args.profile]
    unknown = [profile for profile in profiles if profile != "default" and profile not in PROFILE_CAMPAIGNS]
    if unknown:
        print(f"unknown profile(s): {', '.join(unknown)}", file=sys.stderr)
        return 2
    allowlist = load_allowlist()
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H-%M-%SZ")
    out_dir = Path(args.out) if args.out else REPO_ROOT / "migration" / "reports" / f"shadow-{stamp}"

    results = []
    for profile in profiles:
        try:
            result = diff_profile(profile, out_dir, allowlist)
        except Exception as exc:  # noqa: BLE001 - one profile must not hide the rest
            print(f"{profile}: ERROR {type(exc).__name__}: {exc}", file=sys.stderr)
            results.append({"profile": profile, "ok": False, "sheet_only": -1, "mongo_only": -1,
                            "common": -1, "unexplained": -1})
            continue
        results.append(result)
        print(
            f"{profile}: sheet_only={result['sheet_only']} mongo_only={result['mongo_only']} "
            f"common={result['common']}"
            + ("" if result["ok"] else f" UNEXPLAINED={result['unexplained']}")
        )
    bad = [result for result in results if not result["ok"]]
    print(f"report: {out_dir}")
    if bad:
        print(f"shadow diff FAILED for {len(bad)} profile(s)", file=sys.stderr)
        return 1
    print("shadow diff: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
