"""MongoDB target source for FormFillerouter (PRD 28).

Replaces ``google_sheets.py``: pending forms come from ``forms.next_pending``;
submissions append to ``forms.attempts`` and create an ``outreach`` event with
``channel="form"``.  The mixed email/URL column hack is gone.
"""

from __future__ import annotations

import logging
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from sgc.repo import forms as forms_repo, outreach  # noqa: E402

logger = logging.getLogger(__name__)
CAMPAIGN = "sponsor-forms-2026"
STATUS_MAP = {
    "submitted": "submitted",
    "error": "failed",
    "failed": "failed",
    "no_form_found": "skipped",
    "requires_w9": "requires_w9",
    "skipped": "skipped",
    "dry_run": "pending",
    "pending": "pending",
}


@dataclass
class TargetCompany:
    name: str
    url: str
    notes: str = ""
    form_id: Optional[str] = None


def get_targets(limit: int | None = None) -> list[TargetCompany]:
    targets = []
    for doc in forms_repo.next_pending(limit):
        targets.append(
            TargetCompany(
                name=doc.get("company", ""),
                url=doc.get("url", ""),
                notes="",
                form_id=str(doc.get("_id")),
            )
        )
    logger.info("Read %d pending form(s) from MongoDB.", len(targets))
    return targets


def is_already_submitted(url: str) -> bool:
    return forms_repo.is_submitted(url)


def record_submission(
    company_name: str,
    company_url: str,
    status: str = "submitted",
    error: str | None = None,
) -> bool:
    """Record one attempt; never invents a form row for a direct URL."""
    doc = forms_repo.get_form(company_url)
    if doc is None:
        logger.warning("No forms document for %s; attempt not linked to a form", company_url)
        return False
    normalized = doc["url_normalized"]
    mapped = STATUS_MAP.get(status, "failed")
    if mapped == "submitted":
        forms_repo.mark_submitted(normalized, status="submitted", form_url=doc.get("url", company_url),
                                  agent="formfillerouter")
    else:
        forms_repo.record_attempt(normalized, mapped, error=error, form_url=doc.get("url", company_url),
                                  agent="formfillerouter")
    attempt_no = len(doc.get("attempts") or []) + 1
    event_key = f"form|{doc['_id']}|{attempt_no}"
    outreach.log_event(
        {
            "event_key": event_key,
            "campaign_slug": CAMPAIGN,
            "channel": "form",
            "status": "sent" if mapped == "submitted" else "failed",
            "at": datetime.now(timezone.utc),
            "actor": "autopilot",
            "recipient": {"name": company_name, "url": doc.get("url", company_url)},
            "org_kind": "sponsor_prospect",
            "meta": {"form_url": doc.get("url", company_url), "outcome": mapped, "error": error or ""},
        }
    )
    logger.info("Recorded form attempt %s for %s (%s)", attempt_no, company_name, mapped)
    return True
