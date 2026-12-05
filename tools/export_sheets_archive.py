#!/usr/bin/env python3
"""Archive every manifest tab as CSV for the 30-day rollback window (PRD 30).

The archive is built from the final raw snapshot (``migration/snapshots/<ts>``),
so it never re-reads a live sheet and cannot race the freeze.  ``archive/`` is
gitignored because the CSVs contain PII.

    python tools/export_sheets_archive.py --out archive/sheets-2026-12-05/
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tools import manifest  # noqa: E402


def latest_snapshot() -> Path:
    root = REPO_ROOT / "migration" / "snapshots"
    candidates = sorted(path for path in root.glob("*") if (path / "manifest.json").exists())
    if not candidates:
        raise SystemExit("no snapshot found under migration/snapshots/")
    return candidates[-1]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out")
    parser.add_argument("--snapshot")
    args = parser.parse_args()

    snapshot = Path(args.snapshot) if args.snapshot else latest_snapshot()
    if snapshot.is_file():
        snapshot = snapshot.parent
    summary = json.loads((snapshot / "manifest.json").read_text(encoding="utf-8"))
    out = Path(args.out) if args.out else REPO_ROOT / "archive" / f"sheets-{datetime.now().date()}"
    out.mkdir(parents=True, exist_ok=True)

    manifest_rows = []
    for entry in summary["tabs"]:
        spec = manifest.TAB_BY_KEY.get(f"{entry['sheet']}/{entry['tab']}")
        source_csv = snapshot / entry["csv"]
        if not source_csv.exists():
            print(f"missing snapshot CSV: {source_csv}", file=sys.stderr)
            return 1
        target = out / source_csv.name
        shutil.copyfile(source_csv, target)
        digest = hashlib.sha256(target.read_bytes()).hexdigest()
        manifest_rows.append(
            {
                "spreadsheet_title": entry.get("spreadsheet_title", ""),
                "spreadsheet_id": entry.get("spreadsheet_id", ""),
                "sheet": entry["sheet"],
                "tab": entry["tab"],
                "rows": entry.get("rows", 0),
                "header_mode": entry.get("header_mode", "present"),
                "skip": spec.skip if spec else entry.get("skip"),
                "file": target.name,
                "sha256": digest,
                "archived_at": datetime.now(timezone.utc).isoformat(),
            }
        )
    manifest_path = out / "manifest.json"
    manifest_path.write_text(
        json.dumps(
            {
                "snapshot": str(snapshot.name),
                "created_at": datetime.now(timezone.utc).isoformat(),
                "tabs": manifest_rows,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"archived {len(manifest_rows)} tab(s) from {snapshot.name} -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
