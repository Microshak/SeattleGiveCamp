"""PRD 30: no legacy Sheets code or env switches may remain."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXPORTER = ROOT / "tools" / "export_sheet_view.py"
FORBIDDEN = ("SGC" + "_DATA_BACKEND", "GOOGLE" + "_SHEET_URL", "OUTREACH" + "_TRACKING_TAB", "VENUE" + "_SHEET_URL")


def _python_files():
    for path in ROOT.rglob("*.py"):
        if ".venv" in path.parts or path in (EXPORTER, Path(__file__).resolve()):
            continue
        yield path


def test_legacy_client_only_in_exporter():
    offenders = []
    for path in _python_files():
        if ("gs" + "pread") in path.read_text(encoding="utf-8", errors="ignore"):
            offenders.append(str(path.relative_to(ROOT)))
    assert offenders == []


def test_retired_env_switches_are_gone():
    offenders = []
    for path in _python_files():
        text = path.read_text(encoding="utf-8", errors="ignore")
        for token in FORBIDDEN:
            if token in text:
                offenders.append((str(path.relative_to(ROOT)), token))
    assert offenders == []
