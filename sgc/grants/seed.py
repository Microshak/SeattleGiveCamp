"""The two grant rows the repository already knows about (PRD 50).

There are no grant records in the database.  The only obligations written down
in the repo are TEEEM's two reporting dates; this module is the single place
they live, and ``python -m sgc.cli grants seed`` is the only thing that inserts
them.  Nothing else is seeded — every funder, amount and form URL is entered by
the person using the console.

Running the seed twice is safe: a slug that already exists is reported as
existing and nothing is inserted.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Mapping

from sgc.repo import grants as grants_repo

#: Exactly two rows: TEEEM's progress report and its final report.  The due
#: dates come from the PRD; no amount, funder URL or period is invented.
TEEEM_REPORTS: tuple[dict[str, Any], ...] = (
    {
        "slug": "teeem-progress-report",
        "funder": "TEEEM",
        "purpose": "Progress report",
        "kind": "report",
        "due_date": date(2027, 2, 28),
        "status": "report_due",
        "report_period": "",
    },
    {
        "slug": "teeem-final-report",
        "funder": "TEEEM",
        "purpose": "Final report",
        "kind": "report",
        "due_date": date(2027, 6, 30),
        "status": "report_due",
        "report_period": "",
    },
)


def seed_reports() -> dict[str, list[str]]:
    """Insert the two TEEEM obligations if they are not already stored.

    Returns ``{"inserted": [...], "existing": [...]}`` of slugs.  The module's
    ``grants_repo`` attribute is the seam the offline tests replace.
    """
    inserted: list[str] = []
    existing: list[str] = []
    for row in TEEEM_REPORTS:
        slug = str(row["slug"])
        if grants_repo.exists(slug):
            existing.append(slug)
            continue
        grants_repo.create_grant(dict(row))
        inserted.append(slug)
    return {"inserted": inserted, "existing": existing}


def describe(result: Mapping[str, list[str]]) -> list[str]:
    """The CLI's lines for one seed result."""
    lines = [
        f"inserted {len(result['inserted'])} grant(s); "
        f"{len(result['existing'])} already present"
    ]
    for slug in result["inserted"]:
        lines.append(f"inserted: {slug}")
    for slug in result["existing"]:
        lines.append(f"existing: {slug}")
    return lines
