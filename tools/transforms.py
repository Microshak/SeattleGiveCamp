"""Pure per-tab transforms for the PRD 25 importer.

Each function takes ``(snapshot, spec)`` where ``snapshot`` is one tab's decoded
JSONL object (``header``, ``rows``, ``sheet_id``, ``tab``) and returns records::

    {"entity": "organizations|people|outreach|channels|forms|rejected",
     "key": "...", "doc": {...}, "legacy": [...], "source_rows": n}

The functions do no I/O and no Mongo work, so they are fixture-testable.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path
from typing import Any, Iterable, Optional

from sgc.normalize import (
    html_unescape,
    legacy_event_key,
    normalize_domain,
    normalize_email,
    normalize_name,
    normalize_phone,
    normalize_url,
    org_dedupe_key,
    parse_datetime,
    person_dedupe_key,
    slugify,
    to_int,
)

PUBLIC_EMAIL_DOMAINS = {
    "gmail.com",
    "googlemail.com",
    "yahoo.com",
    "hotmail.com",
    "outlook.com",
    "live.com",
    "msn.com",
    "aol.com",
    "icloud.com",
    "me.com",
    "protonmail.com",
    "comcast.net",
}

SCHOOL_TYPOS = ("belevue college", "lake washtington")


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def _index(header: Iterable[str], *names: str) -> Optional[int]:
    lowered = {str(value).strip().lower(): index for index, value in enumerate(header)}
    for name in names:
        found = lowered.get(name.strip().lower())
        if found is not None:
            return found
    return None


def _cell(row: Iterable[str], index: Optional[int]) -> str:
    if index is None:
        return ""
    values = list(row)
    if index >= len(values):
        return ""
    return html_unescape(values[index]).strip()


def _row(row: Iterable[str], header: Iterable[str], *names: str) -> str:
    return _cell(row, _index(header, *names))


def _legacy(spec, row_number: int, key: str) -> dict[str, Any]:
    return {
        "sheet_id": spec.sheet_id,
        "tab": spec.tab,
        "row": int(row_number),
        "key": str(key)[:200],
    }


def _email(address: str, *, status: str = "unverified", source: str = "import", label: str = "") -> Optional[dict[str, Any]]:
    normalized = normalize_email(address)
    if not normalized:
        return None
    item = {
        "address": address.strip() or normalized,
        "address_normalized": normalized,
        "status": status or "unverified",
        "source": source,
    }
    if label:
        item["label"] = label
    return item


def _phone(
    raw: str,
    *,
    status: str = "new",
    source: str = "import",
    label: Optional[str] = None,
) -> Optional[dict[str, Any]]:
    parsed = normalize_phone(raw)
    if not parsed["e164"]:
        return None
    item = {"e164": parsed["e164"], "raw": parsed["raw"], "status": status, "source": source}
    if label:
        item["label"] = label
    return item


def _notes(text: str, *, by: str = "import", at: Any = None) -> list[dict[str, Any]]:
    if not text.strip():
        return []
    return [{"text": text.strip(), "at": at, "by": by, "source": "sheet"}]


def _safe_domain(value: str, *, allow_public: bool = False) -> str:
    domain = normalize_domain(value)
    if not domain:
        return ""
    if not allow_public and domain in PUBLIC_EMAIL_DOMAINS:
        return ""
    return domain


def _org_key(kind: str, name: str, domain: str = "", city: str = "") -> str:
    safe = _safe_domain(domain)
    if safe:
        return org_dedupe_key(kind, name, domain=safe, city=city)
    return org_dedupe_key(kind, name, domain="", city=city)


def _extra(header: Iterable[str], row: Iterable[str], known: Iterable[str]) -> dict[str, Any]:
    """Keep undeclared columns instead of silently dropping them."""
    known_lower = {name.lower() for name in known}
    out: dict[str, Any] = {}
    for index, name in enumerate(header):
        if not name or name.lower() in known_lower:
            continue
        value = _cell(row, index)
        if value:
            out[name] = value
    return out


def _addr(*parts: str) -> dict[str, str]:
    keys = ("full", "street", "city", "state", "zip")
    return {key: value.strip() for key, value in zip(keys, parts) if value and value.strip()}


def _settings_filter_words(repo_root: Path) -> list[str]:
    source = (repo_root / "GMailer" / "send_org_emails.py").read_text(encoding="utf-8")
    match = re.search(r"(?:stop_words|DEFAULT_STOP_WORDS)\s*=\s*(\[.*?\])", source, re.S)
    if not match:
        raise RuntimeError("could not locate stop_words in GMailer/send_org_emails.py")
    words = ast.literal_eval(match.group(1))
    return [str(word) for word in words]


def settings_seeds(repo_root: Path) -> dict[str, Any]:
    """Settings seeds copied from existing repo data (no invented values)."""
    profile = (repo_root / "FormFillerouter" / "givecamp_profile.yaml").read_text(encoding="utf-8")
    name_match = re.search(r'^\s*name:\s*"([^"]+)"', profile, re.M)
    location_match = re.search(r'^\s*location:\s*"([^"]+)"', profile, re.M)
    date_match = re.search(r'^\s*date_2026:\s*"([^"]+)"', profile, re.M)
    event_name = name_match.group(1) if name_match else ""
    location = location_match.group(1) if location_match else ""
    date_raw = date_match.group(1) if date_match else ""
    event: dict[str, Any] = {"name": event_name, "year": 2026}
    if date_raw:
        event["dates"] = {"start": parse_datetime("2026-10-16"), "end": None, "raw": date_raw}
    if location:
        event["venue"] = {"address": location}
        if "Redmond" in location:
            event["city"] = "Redmond"
    return {
        "filters": {"stop_words": _settings_filter_words(repo_root), "filter_mode": "true"},
        "utm": {"campaign": "volunteer2026", "signup_url": "https://givebutter.com/WlAKAi"},
        "event": event,
    }


# ---------------------------------------------------------------------------
# Organizations
# ---------------------------------------------------------------------------


def filter_charities(snapshot: dict[str, Any], spec) -> list[dict[str, Any]]:
    header, rows = snapshot["header"], snapshot["rows"]
    records: list[dict[str, Any]] = []
    email_counts: dict[str, int] = {}
    prepared: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for offset, row in enumerate(rows):
        row_number = offset + 2  # header is row 1
        charity_id = _row(row, header, "CharityId")
        name = _row(row, header, "Name")
        if not charity_id or not name:
            records.append(
                {
                    "entity": "rejected",
                    "reason": "missing CharityId or Name",
                    "legacy": [_legacy(spec, row_number, charity_id or name)],
                }
            )
            continue
        email = _email(_row(row, header, "Email"), source="irs-export")
        if email:
            key = email["address_normalized"]
            email_counts[key] = email_counts.get(key, 0) + 1
        address = _addr(
            _row(row, header, "EntityFullAddress"),
            _row(row, header, "EntityStreetAddress"),
            _row(row, header, "EntityCity"),
            _row(row, header, "EntityState"),
            _row(row, header, "EntityZip5"),
        )
        attributes: dict[str, Any] = {
            "charity_id": charity_id,
            "irs_status": _row(row, header, "Status"),
            "tax_exempt": _row(row, header, "FederalTaxExemptText"),
            "purpose": _row(row, header, "Purpose"),
            "addresses": {
                "legal": _row(row, header, "LegalFullAddress"),
                "entity": _row(row, header, "EntityFullAddress"),
                "mailing": _row(row, header, "MailingFullAddress"),
            },
            "source": "irs-export",
            "legacy_extra": _extra(
                header,
                row,
                (
                    "CharityId",
                    "Name",
                    "Status",
                    "EntityWebsite",
                    "FederalTaxExemptText",
                    "Email",
                    "Purpose",
                    "EntityPhoneNumber",
                    "LegalFullAddress",
                    "LegalStreetAddress",
                    "LegalCity",
                    "LegalState",
                    "LegalZip5",
                    "EntityFullAddress",
                    "EntityStreetAddress",
                    "EntityCity",
                    "EntityState",
                    "EntityZip5",
                    "MailingFullAddress",
                    "MailingStreetAddress",
                    "MailingCity",
                    "MailingState",
                    "MailingZip5",
                ),
            ),
        }
        attributes = {key: value for key, value in attributes.items() if value not in ("", {}, None)}
        doc: dict[str, Any] = {
            "kind": "nonprofit",
            "name": name,
            "name_normalized": normalize_name(name),
            "dedupe_key": f"nonprofit|charity:{charity_id}",
            "website": normalize_url(_row(row, header, "EntityWebsite")),
            "emails": [email] if email else [],
            "phones": [
                item
                for item in [_phone(_row(row, header, "EntityPhoneNumber"), source="irs-export")]
                if item
            ],
            "attributes": attributes,
            "tags": [],
        }
        domain = _safe_domain(_row(row, header, "EntityWebsite"))
        if domain:
            doc["domain_normalized"] = domain
        if address:
            doc["address"] = address
        prepared.append((doc, {"entity": "organizations", "kind": "nonprofit", "doc": doc,
                               "legacy": [_legacy(spec, row_number, charity_id)]}))

    duplicate_emails = {email for email, count in email_counts.items() if count > 1}
    for doc, record in prepared:
        if any(item["address_normalized"] in duplicate_emails for item in doc["emails"]):
            doc["tags"].append("duplicate-email")
        records.append(record)
    return records


def consulting_companies(snapshot: dict[str, Any], spec) -> list[dict[str, Any]]:
    header, rows = snapshot["header"], snapshot["rows"]
    records = []
    for offset, row in enumerate(rows):
        row_number = offset + 2
        name = _row(row, header, "Name")
        if not name:
            records.append({"entity": "rejected", "reason": "missing Name",
                            "legacy": [_legacy(spec, row_number, "")]})
            continue
        website = _row(row, header, "website")
        raw_email = _row(row, header, "email")
        email_status = _row(row, header, "email_status") or "unverified"
        if email_status not in {"verified-published", "unconfirmed", "unverified", "mx-candidate", "bounced", "invalid"}:
            email_status = "unverified"
        email = _email(raw_email, status=email_status, source="clutch")
        domain = _safe_domain(website) or _safe_domain(raw_email)
        city = _row(row, header, "city") or "Seattle, WA"
        doc: dict[str, Any] = {
            "kind": "consulting_firm",
            "name": name,
            "name_normalized": normalize_name(name),
            "dedupe_key": _org_key("consulting_firm", name, domain, city),
            "website": normalize_url(website),
            "emails": [email] if email else [],
            "attributes": {
                "source": _row(row, header, "source"),
                "services": _row(row, header, "services"),
                "company_size": _row(row, header, "company_size"),
                "tracked_link": _row(row, header, "tracked_link"),
                "clutch_url": _row(row, header, "clutch_url"),
                "dnb_url": _row(row, header, "dnb_url"),
                "email_status": email_status,
            },
            "pipeline": {"stage": "not_contacted"},
            "address": {"city": city},
            "legacy": [],
        }
        if domain:
            doc["domain_normalized"] = domain
        contact_name = _row(row, header, "contact_name")
        if contact_name:
            doc["contact"] = {"name": contact_name}
        notes = _row(row, header, "notes")
        if notes:
            doc["notes"] = _notes(notes)
        doc["attributes"] = {k: v for k, v in doc["attributes"].items() if v}
        records.append({"entity": "organizations", "kind": "consulting_firm", "doc": doc,
                        "legacy": [_legacy(spec, row_number, name)]})
    return records


def _venue_common(row, header) -> dict[str, Any]:
    name = _row(row, header, "Name")
    city = _row(row, header, "city")
    website = _row(row, header, "website")
    domain = _safe_domain(website)
    return {"name": name, "city": city, "website": website, "domain": domain,
            "key": _org_key("venue", name, "", city)}


def venue_sources(snapshot: dict[str, Any], spec) -> list[dict[str, Any]]:
    header, rows = snapshot["header"], snapshot["rows"]
    records = []
    for offset, row in enumerate(rows):
        row_number = offset + 2
        base = _venue_common(row, header)
        if not base["name"]:
            records.append({"entity": "rejected", "reason": "missing Name",
                            "legacy": [_legacy(spec, row_number, "")]})
            continue
        priority = to_int(_row(row, header, "priority"))
        discovery = {
            "status": _row(row, header, "status"),
            "found": _row(row, header, "found"),
            "last_run": _row(row, header, "last_run"),
            "source_url": _row(row, header, "source_url"),
            "url_status": _row(row, header, "url_status"),
            "url_source": _row(row, header, "url_source"),
            "url_candidates": _row(row, header, "url_candidates"),
            "phone": _row(row, header, "phone"),
            "email": _row(row, header, "email"),
        }
        doc: dict[str, Any] = {
            "kind": "venue",
            "name": base["name"],
            "name_normalized": normalize_name(base["name"]),
            "dedupe_key": base["key"],
            "website": normalize_url(base["website"]),
            "attributes": {
                "venue": {"category": _row(row, header, "category"), "priority": priority},
                "discovery": {k: v for k, v in discovery.items() if v != ""},
            },
            "pipeline": {"stage": "new"},
            "legacy": [],
        }
        if base["domain"]:
            doc["domain_normalized"] = base["domain"]
        if base["city"]:
            doc["address"] = {"city": base["city"]}
        phone = _phone(_row(row, header, "phone"), source="discovery")
        email = _email(_row(row, header, "email"), source="discovery")
        if phone:
            doc["phones"] = [phone]
        if email:
            doc["emails"] = [email]
        notes = _row(row, header, "notes")
        if notes:
            doc["notes"] = _notes(notes)
        records.append({"entity": "organizations", "kind": "venue", "doc": doc,
                        "legacy": [_legacy(spec, row_number, base["name"])]})
    return records


def venues(snapshot: dict[str, Any], spec) -> list[dict[str, Any]]:
    header, rows = snapshot["header"], snapshot["rows"]
    records = []
    for offset, row in enumerate(rows):
        row_number = offset + 2
        base = _venue_common(row, header)
        if not base["name"]:
            records.append({"entity": "rejected", "reason": "missing Name",
                            "legacy": [_legacy(spec, row_number, "")]})
            continue
        phone_status_raw = _row(row, header, "phone_status")
        if phone_status_raw in ("verified", "bad"):
            phone_status, phone_source = phone_status_raw, "manual"
        elif phone_status_raw in ("regex", "llm", "search-snippet"):
            phone_status, phone_source = "new", phone_status_raw
        else:
            phone_status, phone_source = "new", "import"
        phones = []
        primary = _phone(_row(row, header, "phone"), status=phone_status, source=phone_source,
                         label=_row(row, header, "phone_label") or None)
        if primary:
            phones.append(primary)
        alt = _phone(_row(row, header, "phone_alt"), status=phone_status, source=phone_source, label="alternate")
        if alt and alt["e164"] not in {item["e164"] for item in phones}:
            phones.append(alt)

        email_status_raw = _row(row, header, "email_status")
        email_status = {
            "unresolved": "unverified",
            "mx-candidate": "mx-candidate",
            "verified-published": "verified-published",
            "unconfirmed": "unconfirmed",
            "bounced": "bounced",
            "invalid": "invalid",
        }.get(email_status_raw, "unverified")
        emails = []
        primary_email = _email(_row(row, header, "Email"), status=email_status, source="venue-sheet")
        if primary_email:
            emails.append(primary_email)
        alt_email = _email(_row(row, header, "email_alt"), status=email_status, source="venue-sheet", label="alternate")
        if alt_email and alt_email["address_normalized"] not in {item["address_normalized"] for item in emails}:
            emails.append(alt_email)

        call_status = _row(row, header, "call_status") or "new"
        stage = {"new": "new", "contacted": "contacted", "visit scheduled": "visit_scheduled",
                 "visit_scheduled": "visit_scheduled", "declined": "declined",
                 "no response": "no_response", "no_response": "no_response"}.get(call_status, "new")
        priority = to_int(_row(row, header, "priority"))
        doc: dict[str, Any] = {
            "kind": "venue",
            "name": base["name"],
            "name_normalized": normalize_name(base["name"]),
            "dedupe_key": base["key"],
            "website": normalize_url(base["website"]),
            "phones": phones,
            "emails": emails,
            "attributes": {
                "venue": {
                    "category": _row(row, header, "category"),
                    "priority": priority,
                    "tracked_link": _row(row, header, "tracked_link"),
                    "source_url": _row(row, header, "source_url"),
                    "department": _row(row, header, "department"),
                    "contact_name": _row(row, header, "contact_name"),
                    "contact_title": _row(row, header, "contact_title"),
                    "address": _row(row, header, "address"),
                },
            },
            "pipeline": {"stage": stage},
            "legacy": [],
        }
        if priority is not None:
            doc["pipeline"]["priority"] = priority
        best_time = _row(row, header, "best_time")
        if best_time:
            doc["pipeline"]["best_time"] = best_time
        if base["domain"]:
            doc["domain_normalized"] = base["domain"]
        if base["city"]:
            doc["address"] = {"city": base["city"]}
        notes = _row(row, header, "notes")
        if notes:
            doc["notes"] = _notes(notes)
        doc["attributes"]["venue"] = {k: v for k, v in doc["attributes"]["venue"].items() if v not in ("", None)}
        records.append({"entity": "organizations", "kind": "venue", "doc": doc,
                        "legacy": [_legacy(spec, row_number, base["name"])]})

        outcome = _row(row, header, "call_outcome")
        call_date = parse_datetime(_row(row, header, "call_date"))
        if outcome or call_date:
            phone = phones[0]["e164"] if phones else ""
            event_key = f"call|{base['key']}|{(call_date.date().isoformat() if call_date else 'undated')}|1"
            records.append(
                {
                    "entity": "outreach",
                    "key": event_key,
                    "doc": {
                        "event_key": event_key,
                        "campaign_slug": "venue-2026",
                        "channel": "phone_call",
                        "status": "sent",
                        "at": call_date,
                        "sequence": offset + 1,
                        "actor": "import",
                        "recipient": {"name": base["name"], "phone_e164": phone},
                        "org_kind": "venue",
                        "meta": {"outcome": outcome, "note": notes},
                    },
                    "legacy": [_legacy(spec, row_number, base["name"])],
                }
            )
    return records


def sponsor_nonprofits(snapshot: dict[str, Any], spec) -> list[dict[str, Any]]:
    header, rows = snapshot["header"], snapshot["rows"]
    records = []
    for offset, row in enumerate(rows):
        row_number = offset + 2
        name = _row(row, header, "Name")
        email = _email(_row(row, header, "Email"), source="sponsors-sheet")
        if not name:
            records.append({"entity": "rejected", "reason": "missing Name",
                            "legacy": [_legacy(spec, row_number, "")]})
            continue
        domain = _safe_domain(email["address"]) if email else ""
        doc = {
            "kind": "sponsor_prospect",
            "name": name,
            "name_normalized": normalize_name(name),
            "dedupe_key": _org_key("sponsor_prospect", name, domain, ""),
            "emails": [email] if email else [],
            "attributes": {"source": "sponsors-nonprofits-tab", "legacy_label": "Nonprofits"},
            "pipeline": {"stage": "not_contacted"},
            "legacy": [],
        }
        if domain:
            doc["domain_normalized"] = domain
        records.append({"entity": "organizations", "kind": "sponsor_prospect", "doc": doc,
                        "legacy": [_legacy(spec, row_number, name)]})
    return records


def sponsor_companies(snapshot: dict[str, Any], spec) -> list[dict[str, Any]]:
    rows = snapshot["rows"]
    records = []
    for offset, row in enumerate(rows):
        row_number = offset + 1  # no header
        website = _cell(row, 0)
        name = _cell(row, 1)
        domain = _safe_domain(website)
        if not domain or " " in domain or "." not in domain:
            records.append({"entity": "rejected", "reason": "not URL-shaped",
                            "legacy": [_legacy(spec, row_number, website)]})
            continue
        if not name:
            name = domain
        doc = {
            "kind": "sponsor_prospect",
            "name": name,
            "name_normalized": normalize_name(name),
            "dedupe_key": _org_key("sponsor_prospect", name, domain, ""),
            "website": normalize_url(website),
            "domain_normalized": domain,
            "attributes": {"source": "sponsors-companies-tab", "legacy_label": "Companies"},
            "pipeline": {"stage": "not_contacted"},
            "tags": [] if _cell(row, 1) else ["name-from-domain"],
            "legacy": [],
        }
        records.append({"entity": "organizations", "kind": "sponsor_prospect", "doc": doc,
                        "legacy": [_legacy(spec, row_number, domain)]})
    return records


# ---------------------------------------------------------------------------
# People
# ---------------------------------------------------------------------------


def _people_tab(snapshot: dict[str, Any], spec, role: str) -> list[dict[str, Any]]:
    header, rows = snapshot["header"], snapshot["rows"]
    records = []
    for offset, row in enumerate(rows):
        row_number = offset + 2
        name = _row(row, header, "Name")
        address = _row(row, header, "Email")
        email = _email(address, source=f"{spec.sheet}-sheet")
        if not email:
            records.append({"entity": "rejected", "reason": "invalid or missing email",
                            "legacy": [_legacy(spec, row_number, name)]})
            continue
        attributes: dict[str, Any] = {}
        for column in ("When", "Phone", "Comment"):
            value = _row(row, header, column)
            if value:
                attributes[column.lower()] = value
        phone = _phone(_row(row, header, "Phone"))
        display_name = name or email["address_normalized"]
        doc = {
            "name": {"full": display_name},
            "name_normalized": normalize_name(display_name),
            "dedupe_key": person_dedupe_key(display_name, email["address_normalized"]),
            "roles": [role],
            "emails": [email],
            "legacy": [],
        }
        if phone:
            doc["phones"] = [phone]
        if attributes:
            doc["attributes"] = attributes
        records.append({"entity": "people", "key": email["address_normalized"], "doc": doc,
                        "legacy": [_legacy(spec, row_number, email["address_normalized"])]})
    return records


def people_alumn(snapshot, spec):
    return _people_tab(snapshot, spec, "alumni")


def people_volunteer(snapshot, spec):
    return _people_tab(snapshot, spec, "volunteer")


def people_alum(snapshot, spec):
    return _people_tab(snapshot, spec, "alumni")


# ---------------------------------------------------------------------------
# Outreach ledgers
# ---------------------------------------------------------------------------


def _ledger(snapshot: dict[str, Any], spec, *, email_index: int = 2, name_index: int = 0,
            actor_index: int = 1) -> list[dict[str, Any]]:
    header, rows = snapshot["header"], snapshot["rows"]
    records = []
    for offset, row in enumerate(rows):
        row_number = offset + 2
        name = _cell(row, name_index)
        email_raw = _cell(row, email_index)
        email = normalize_email(email_raw)
        if not email:
            records.append({"entity": "rejected", "reason": "invalid email in ledger",
                            "legacy": [_legacy(spec, row_number, email_raw or name)]})
            continue
        actor = _cell(row, actor_index) or "import"
        event_key = legacy_event_key(spec.campaign_slug, "email", email)
        doc = {
            "event_key": event_key,
            "campaign_slug": spec.campaign_slug,
            "channel": "email",
            "status": "sent",
            "at": None,
            "sequence": offset + 1,
            "actor": actor.lower() if actor else "import",
            "recipient": {"name": name, "email": email_raw, "email_normalized": email},
            "org_kind": "",
            "meta": {},
        }
        records.append({"entity": "outreach", "key": event_key, "doc": doc,
                        "legacy": [_legacy(spec, row_number, email)]})
    return records


def outreach_charities(snapshot, spec):
    return _ledger(snapshot, spec, email_index=2, name_index=0, actor_index=1)


def outreach_alumni(snapshot, spec):
    return _ledger(snapshot, spec, email_index=2, name_index=0, actor_index=1)


def outreach_university(snapshot, spec):
    return _ledger(snapshot, spec, email_index=2, name_index=0, actor_index=1)


def outreach_groups(snapshot, spec):
    return _ledger(snapshot, spec, email_index=2, name_index=0, actor_index=1)


def outreach_colleges(snapshot, spec):
    return _ledger(snapshot, spec, email_index=2, name_index=0, actor_index=1)


def sponsors_tracking(snapshot: dict[str, Any], spec) -> list[dict[str, Any]]:
    header, rows = snapshot["header"], snapshot["rows"]
    records = []
    for offset, row in enumerate(rows):
        row_number = offset + 2
        name = _row(row, header, "Name")
        value = _row(row, header, "Email")
        if "@" in value:
            email = normalize_email(value)
            if not email:
                records.append({"entity": "rejected", "reason": "invalid email in mixed ledger",
                                "legacy": [_legacy(spec, row_number, value)]})
                continue
            event_key = legacy_event_key("sponsors-2026", "email", email)
            records.append(
                {
                    "entity": "outreach",
                    "key": event_key,
                    "doc": {
                        "event_key": event_key,
                        "campaign_slug": "sponsors-2026",
                        "channel": "email",
                        "status": "sent",
                        "at": None,
                        "sequence": offset + 1,
                        "actor": _row(row, header, "Who").lower() or "import",
                        "recipient": {"name": name, "email": value, "email_normalized": email},
                        "org_kind": "sponsor_prospect",
                    },
                    "legacy": [_legacy(spec, row_number, email)],
                }
            )
        elif value.lower().startswith("http"):
            url = normalize_url(value)
            if not url:
                records.append({"entity": "rejected", "reason": "invalid form URL",
                                "legacy": [_legacy(spec, row_number, value)]})
                continue
            records.append(
                {
                    "entity": "forms",
                    "key": url,
                    "doc": {
                        "company": name,
                        "url": value,
                        "url_normalized": url,
                        "status": "submitted",
                        "attempts": [{"at": None, "status": "submitted", "form_url": value}],
                        "submitted_at": None,
                        "agent": "import",
                    },
                    "legacy": [_legacy(spec, row_number, url)],
                }
            )
        else:
            records.append({"entity": "rejected", "reason": "mixed ledger value is neither email nor URL",
                            "legacy": [_legacy(spec, row_number, value or name)]})
    return records


# ---------------------------------------------------------------------------
# Colleges, groups, channels, forms
# ---------------------------------------------------------------------------


def colleges(snapshot: dict[str, Any], spec) -> list[dict[str, Any]]:
    header, rows = snapshot["header"], snapshot["rows"]
    records = []
    for offset, row in enumerate(rows):
        row_number = offset + 2
        name = _row(row, header, "Name")
        email = _email(_row(row, header, "Email"), source="colleges-sheet")
        if not name:
            records.append({"entity": "rejected", "reason": "missing Name",
                            "legacy": [_legacy(spec, row_number, "")]})
            continue
        doc = {
            "kind": "college",
            "name": name,
            "name_normalized": normalize_name(name),
            "dedupe_key": _org_key("college", name),
            "emails": [email] if email else [],
            "attributes": {"school": name, "source": "college-sheet"},
            "tags": ["college-department"],
            "legacy": [],
        }
        records.append({"entity": "organizations", "kind": "college", "doc": doc,
                        "legacy": [_legacy(spec, row_number, name)]})
    return records


def university_career_centers(snapshot: dict[str, Any], spec) -> list[dict[str, Any]]:
    header, rows = snapshot["header"], snapshot["rows"]
    records = []
    for offset, row in enumerate(rows):
        row_number = offset + 2
        name = _row(row, header, "Name")
        email = _email(_row(row, header, "Email"), source="career-centers-sheet")
        if not name:
            records.append({"entity": "rejected", "reason": "missing Name",
                            "legacy": [_legacy(spec, row_number, "")]})
            continue
        school = re.split(r"\s+[—–-]\s+", name, maxsplit=1)[0].strip()
        doc = {
            "kind": "college",
            "name": name,
            "name_normalized": normalize_name(name),
            "dedupe_key": _org_key("college", name),
            "emails": [email] if email else [],
            "attributes": {"school": school, "source": "career-centers-sheet"},
            "tags": ["career-center"],
            "legacy": [],
        }
        records.append({"entity": "organizations", "kind": "college", "doc": doc,
                        "legacy": [_legacy(spec, row_number, name)]})
    return records


def student_groups(snapshot: dict[str, Any], spec) -> list[dict[str, Any]]:
    header, rows = snapshot["header"], snapshot["rows"]
    records = []
    for offset, row in enumerate(rows):
        row_number = offset + 2
        name = _row(row, header, "Name")
        email = _email(_row(row, header, "Email"), source="student-groups-sheet")
        school_raw = _row(row, header, "School")
        if not name:
            records.append({"entity": "rejected", "reason": "missing Name",
                            "legacy": [_legacy(spec, row_number, "")]})
            continue
        tags = []
        if any(typo in normalize_name(school_raw) for typo in SCHOOL_TYPOS):
            tags.append("school-typo")
        doc: dict[str, Any] = {
            "kind": "student_group",
            "name": name,
            "name_normalized": normalize_name(name),
            "dedupe_key": _org_key("student_group", name),
            "emails": [email] if email else [],
            "attributes": {"school": school_raw, "source": "student-groups-sheet"},
            "tags": tags,
            "legacy": [],
        }
        linkedin = _row(row, header, "LinkedIn")
        if linkedin:
            doc["social"] = {"linkedin": linkedin}
        records.append({"entity": "organizations", "kind": "student_group", "doc": doc,
                        "legacy": [_legacy(spec, row_number, name)]})
    return records


def volunteer_channels(snapshot: dict[str, Any], spec) -> list[dict[str, Any]]:
    header, rows = snapshot["header"], snapshot["rows"]
    records = []
    for offset, row in enumerate(rows):
        row_number = offset + 2
        channel_id = _row(row, header, "channel_id")
        if not channel_id:
            records.append({"entity": "rejected", "reason": "missing channel_id",
                            "legacy": [_legacy(spec, row_number, "")]})
            continue
        platform = _row(row, header, "platform").lower() or "other"
        allowed = {"reddit", "meetup", "discord", "linkedin", "idealist", "volunteermatch",
                   "benevity", "geekwire", "unstop", "devpost", "mlh", "hackerearth", "other"}
        if platform not in allowed:
            platform = "other"
        posted_at = parse_datetime(_row(row, header, "posted_at"))
        tracked_link = _row(row, header, "tracked_link")
        utm: dict[str, str] = {}
        if "?" in tracked_link:
            from urllib.parse import parse_qsl, urlsplit

            utm = {k: v for k, v in parse_qsl(urlsplit(tracked_link).query) if k.startswith("utm_")}
        copy_text = _row(row, header, "copy")
        source_file = f"volunteer_campaign/outreach/{channel_id}.md"
        copy_doc: dict[str, Any] = {"text": copy_text, "format": "markdown"}
        if source_file and (Path("volunteer_campaign/outreach") / f"{channel_id}.md").exists():
            copy_doc["source_file"] = source_file
        doc: dict[str, Any] = {
            "channel_id": channel_id,
            "campaign_slug": "volunteer-channels-2026",
            "name": _row(row, header, "channel_name") or channel_id,
            "platform": platform,
            "target_url": _row(row, header, "target_url"),
            "tracked_link": tracked_link,
            "utm": {
                "source": utm.get("utm_source", ""),
                "medium": utm.get("utm_medium", ""),
                "content": utm.get("utm_content", ""),
            },
            "copy": copy_doc,
            "status": _row(row, header, "status") or "new",
            "priority": offset + 1,
            "legacy": [],
        }
        if posted_at:
            doc["posted_at"] = posted_at
        notes = _row(row, header, "notes")
        if notes:
            doc["notes"] = _notes(notes, by="import")
        clicks = to_int(_row(row, header, "clicks_signups"))
        doc["metrics"] = {"clicks": None, "signups": clicks}
        records.append({"entity": "channels", "key": channel_id, "doc": doc,
                        "legacy": [_legacy(spec, row_number, channel_id)]})
    return records


def forms(snapshot: dict[str, Any], spec) -> list[dict[str, Any]]:
    header, rows = snapshot["header"], snapshot["rows"]
    records = []
    seen: dict[str, int] = {}
    for offset, row in enumerate(rows):
        row_number = offset + 2
        company = _row(row, header, "Company")
        url_raw = _row(row, header, "URL")
        url = normalize_url(url_raw)
        if not url:
            records.append({"entity": "rejected", "reason": "invalid URL",
                            "legacy": [_legacy(spec, row_number, url_raw)]})
            continue
        if url in seen:
            raise ValueError(
                f"duplicate form URL in {spec.key}: rows {seen[url]} and {row_number} -> {url}"
            )
        seen[url] = row_number
        doc = {
            "company": company,
            "url": url_raw,
            "url_normalized": url,
            "status": "pending",
            "attempts": [],
            "legacy": [],
        }
        records.append({"entity": "forms", "key": url, "doc": doc,
                        "legacy": [_legacy(spec, row_number, url)]})
    return records


# ---------------------------------------------------------------------------
# Dispatch
# ---------------------------------------------------------------------------

TRANSFORMS = {
    "charities/Filtered Charities": filter_charities,
    "charities/Outreach Tracking": outreach_charities,
    "charities/Consulting Companies": consulting_companies,
    "charities/Venue Sources": venue_sources,
    "charities/Venues": venues,
    "sponsors/Nonprofits": sponsor_nonprofits,
    "sponsors/Companies": sponsor_companies,
    "sponsors/Tracking": sponsors_tracking,
    "sponsors/Forms": forms,
    "alumni/Alumn": people_alumn,
    "alumni/Tracking": outreach_alumni,
    "volunteers/Volunteer": people_volunteer,
    "volunteers/Alum": people_alum,
    "channels/Volunteer Channels": volunteer_channels,
    "channels/University Career Centers": university_career_centers,
    "channels/University Tracking": outreach_university,
    "groups/Group": student_groups,
    "groups/Tracking": outreach_groups,
    "colleges/College": colleges,
    "colleges/Tracking": outreach_colleges,
}


def transform_tab(spec, snapshot: dict[str, Any]) -> list[dict[str, Any]]:
    """Dispatch one tab.  Skipped tabs return an empty list."""
    if spec.skip:
        return []
    try:
        transform = TRANSFORMS[spec.key]
    except KeyError as exc:  # pragma: no cover - manifest/transform drift guard
        raise RuntimeError(f"no transform registered for {spec.key}") from exc
    return transform(snapshot, spec)
