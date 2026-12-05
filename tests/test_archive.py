"""PRD 30 archive: every archived tab's row count matches the snapshot manifest."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
ARCHIVES = sorted((ROOT / "archive").glob("sheets-*"))


@pytest.mark.skipif(not ARCHIVES, reason="archive is gitignored; run export_sheets_archive.py")
def test_archive_row_counts_match_manifest():
    archive = ARCHIVES[-1]
    manifest = json.loads((archive / "manifest.json").read_text(encoding="utf-8"))
    assert len(manifest["tabs"]) == 24
    for entry in manifest["tabs"]:
        rows = list(csv.reader((archive / entry["file"]).open(encoding="utf-8")))
        data_rows = len(rows) if entry["header_mode"] == "absent" else max(0, len(rows) - 1)
        assert data_rows == entry["rows"], entry["tab"]
