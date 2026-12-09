"""The grant form filler: answers first, then a browser that stops one click short.

``answers_from`` is the pure part.  It joins three sources into the one answer
set every funder form is offered:

* ``facts.yaml`` — legal name, EIN, 501(c)(3) status, address, founded year and
  contact details.  A fact that is not set is *omitted*, never filled with a
  placeholder: a blank the person notices beats a wrong value typed into a live
  portal.
* the **grant profile** — mission, narrative, budget and outcomes, the long
  answers that live once in ``settings.grant_profile`` rather than per form.
* the **ledger** — the programme's own numbers (organisations reached,
  volunteers, campaigns run), read from the same repositories the rosters use.

``GrantFormDriver`` is the browser part.  It navigates, types every answer whose
field it recognises, attaches the profile's documents when the page has a file
input, takes the evidence screenshot and returns ``ready``.  It never clicks:
the run's last line is "stopped before submit", and the person in front of
Chrome presses the button.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable, Iterator, Mapping, Optional

from sgc.channels.base import TERMINAL_STATES, Step, fill_first
from sgc.config import REPO_ROOT

#: The answer keys, in the order the driver offers them to a form.
ANSWER_LABELS: dict[str, str] = {
    "legal_name": "Legal name",
    "ein": "EIN",
    "status": "501(c)(3) status",
    "address": "Address",
    "founded": "Year founded",
    "contact_email": "Contact email",
    "website": "Website",
    "mission": "Mission statement",
    "narrative": "Project narrative",
    "budget": "Budget",
    "outcomes": "Outcomes",
    "organizations_reached": "Organisations reached",
    "volunteers": "Volunteers",
    "campaigns_run": "Campaigns run",
}

#: Field selector heuristics, one list per answer.  Funder portals all rename
#: their inputs, so a driver tries several spellings and skips a field it cannot
#: find rather than typing into the wrong box.
SELECTORS: dict[str, tuple[str, ...]] = {
    "legal_name": (
        "input[name*=legal i]",
        "input[name*=organization i]",
        "input[name*=org_name i]",
        "input[id*=legal i]",
    ),
    "ein": (
        "input[name*=ein i]",
        "input[name*=tax_id i]",
        "input[name*=taxid i]",
        "input[id*=ein i]",
    ),
    "status": (
        "input[name*=status i]",
        "input[name*=501c3 i]",
        "input[id*=status i]",
    ),
    "address": (
        "input[name*=address i]",
        "input[name*=street i]",
        "textarea[name*=address i]",
    ),
    "founded": (
        "input[name*=founded i]",
        "input[name*=established i]",
        "input[name*=year i]",
    ),
    "contact_email": ("input[type=email]", "input[name*=email i]"),
    "website": ("input[name*=website i]", "input[name*=url i]"),
    "mission": ("textarea[name*=mission i]", "textarea[name*=purpose i]"),
    "narrative": (
        "textarea[name*=narrative i]",
        "textarea[name*=project i]",
        "textarea[name*=description i]",
    ),
    "budget": (
        "textarea[name*=budget i]",
        "input[name*=budget i]",
        "textarea[name*=expenses i]",
    ),
    "outcomes": (
        "textarea[name*=outcome i]",
        "textarea[name*=impact i]",
        "textarea[name*=results i]",
    ),
    "organizations_reached": (
        "input[name*=organizations i]",
        "input[name*=reached i]",
        "input[name*=served i]",
    ),
    "volunteers": (
        "input[name*=volunteer i]",
        "input[name*=participants i]",
    ),
    "campaigns_run": (
        "input[name*=campaign i]",
        "input[name*=projects i]",
    ),
}

#: The profile keys that are typed into long-form boxes, in form order.
PROFILE_KEYS = ("mission", "narrative", "budget", "outcomes")

#: The ledger keys ``answers_from`` understands.
LEDGER_KEYS = ("organizations_reached", "volunteers", "campaigns_run")

#: The step that ends a successful run.  The exact sentence §7.6 greps for.
STOPPED = (
    "stopped before submit — read the form in Chrome, correct anything it "
    "disagrees with, and press submit yourself."
)


def _address(org: Any) -> str:
    """The one-line address, or ``""`` when the street is not known yet.

    ``facts.yaml`` may carry only a state while the venue address is still being
    confirmed.  A state alone is not an address, so the answer is omitted and
    the detail page shows the gap instead.
    """
    address = getattr(org, "address", None)
    if address is None or not str(getattr(address, "line1", "") or "").strip():
        return ""
    parts = [
        str(getattr(address, "line1", "") or "").strip(),
        str(getattr(address, "city", "") or "").strip(),
        f"{getattr(address, 'state', '') or ''} {getattr(address, 'zip', '') or ''}".strip(),
    ]
    return ", ".join(part for part in parts if part)


def answers_from(
    profile: Optional[Mapping[str, Any]],
    facts: Any,
    ledger: Optional[Mapping[str, Any]],
) -> dict[str, str]:
    """Join facts, the grant profile and the ledger into one answer set.

    Empty values are left out, so the driver can never type a placeholder into a
    live form.  The return is an ordered ``dict`` (insertion order = form order).
    """
    answers: dict[str, str] = {}
    org = getattr(facts, "org", None)
    if org is not None:
        for key, value in (
            ("legal_name", getattr(org, "legal_name", "")),
            ("ein", getattr(org, "ein", "")),
            ("status", getattr(org, "status", "")),
            ("address", _address(org)),
            ("founded", getattr(org, "founded", "")),
        ):
            text = str(value or "").strip()
            if text:
                answers[key] = text
    contact = getattr(facts, "contact", None)
    email = str(getattr(contact, "email", "") or "").strip() if contact else ""
    if email:
        answers["contact_email"] = email
    links = getattr(facts, "links", None)
    site = str(getattr(links, "site", "") or "").strip() if links else ""
    if site:
        answers["website"] = site

    source = profile or {}
    for key in PROFILE_KEYS:
        text = str(source.get(key) or "").strip()
        if text:
            answers[key] = text

    for key in LEDGER_KEYS:
        value = (ledger or {}).get(key)
        if value is None:
            continue
        try:
            answers[key] = f"{int(value):,}"
        except (TypeError, ValueError):
            continue
    return answers


def document_files(documents: Optional[Iterable[Any]]) -> list[str]:
    """The absolute paths of profile documents that exist on disk.

    Paths in ``settings.grant_profile`` are stored relative to the repo root
    (``Fundraising/grants/…``); a path that no longer exists is skipped, so the
    driver never tries to attach a missing file.
    """
    files: list[str] = []
    for entry in documents or ():
        raw = ""
        if isinstance(entry, Mapping):
            raw = str(entry.get("path") or "").strip()
        elif isinstance(entry, str):
            raw = entry.strip()
        if not raw:
            continue
        path = Path(raw)
        if not path.is_absolute():
            path = REPO_ROOT / path
        if path.is_file():
            files.append(str(path))
    return files


class GrantFormDriver:
    """Fill one funder portal and stop at the last click."""

    name = "grant form"
    needs = "form"

    def run(
        self,
        session: Any,
        grant: Mapping[str, Any],
        answers: Mapping[str, str],
        documents: Optional[Iterable[Any]] = None,
    ) -> Iterator[Step]:
        url = str(grant.get("url") or "").strip()
        if not url:
            yield Step(
                "needs_human",
                "no form URL recorded — add the funder's form URL on the grant "
                "page, then run this again.",
            )
            return
        session.goto(url)
        yield Step("running", f"opened {url}")

        typed = 0
        missed: list[str] = []
        for key, value in answers.items():
            selectors = SELECTORS.get(key)
            if not selectors:
                continue
            if fill_first(session, selectors, value):
                typed += 1
                yield Step("running", f"typed {ANSWER_LABELS[key]}")
            else:
                missed.append(ANSWER_LABELS[key])
        if missed:
            yield Step(
                "running",
                f"{len(missed)} answer(s) had no matching field on this page: "
                f"{', '.join(missed)} — add them by hand in Chrome.",
            )

        files = document_files(documents)
        if files:
            attach = getattr(session, "set_input_files", None)
            if attach is not None and session.exists("input[type=file]"):
                try:
                    attach("input[type=file]", files)
                    yield Step(
                        "running",
                        f"attached {len(files)} document(s) from the grant profile",
                    )
                except Exception as exc:  # a picker that refuses is a note, not a crash
                    yield Step(
                        "running",
                        f"the document picker refused the files: {exc}",
                    )
            else:
                yield Step(
                    "running",
                    f"{len(files)} document(s) are in the grant profile; this "
                    "page has no file input to attach them to.",
                )

        screenshot = session.stop_before_submit(
            f"grant-{grant.get('slug') or 'form'}"
        )
        if typed == 0:
            yield Step(
                "needs_human",
                "the form has no field this answer set recognises, so nothing was "
                f"typed. {STOPPED}",
                screenshot=screenshot,
            )
            return
        yield Step("ready", STOPPED, screenshot=screenshot)


DEFAULT_DRIVER = GrantFormDriver()


def run_fill(
    driver: Any,
    session: Any,
    grant: Mapping[str, Any],
    answers: Mapping[str, str],
    documents: Optional[Iterable[Any]] = None,
) -> Iterator[Step]:
    """The opening step, the driver's steps, and a stop at the first terminal one."""
    funder = str(grant.get("funder") or grant.get("slug") or "this grant")
    yield Step("running", f"driving {funder} — a grant form")
    for step in driver.run(session, grant, answers, documents):
        yield step
        if step.state in TERMINAL_STATES:
            return
    yield Step(
        "failed",
        "the grant driver ended without a result. Nothing was submitted.",
    )


# ---------------------------------------------------------------------------
# The ledger the answers quote
# ---------------------------------------------------------------------------


def ledger() -> dict[str, int]:
    """The programme's own numbers, read from the committed repositories.

    Definitions, so a funder question has an answer with a paper trail:

    * ``organizations_reached`` — nonprofit organisations on the roster;
    * ``volunteers`` — people carrying the ``volunteer`` role;
    * ``campaigns_run`` — campaigns the console has sent or a person marked done.
    """
    from sgc.repo import campaigns as campaigns_repo
    from sgc.repo import organizations as orgs_repo
    from sgc.repo import people as people_repo

    campaigns = campaigns_repo.list_campaigns()
    return {
        "organizations_reached": orgs_repo.count_orgs(),
        "volunteers": people_repo.count_people(role="volunteer"),
        "campaigns_run": sum(
            1
            for row in campaigns
            if str(row.get("state") or "") == "sent"
            or str(row.get("status") or "") == "done"
        ),
    }
