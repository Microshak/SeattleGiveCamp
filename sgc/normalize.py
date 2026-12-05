"""Pure normalization helpers shared by importers and repositories.

Every function is pure (no I/O) and returns a value that is safe to index.  The
rules are the seven documented in ``docs/mongo-migration/02-target-schema.md §5``.
Empty or invalid input becomes ``""`` / ``None`` rather than raising; validators
and the schema decide what is required.
"""

from __future__ import annotations

import html
import re
import unicodedata
from datetime import date, datetime, timezone
from typing import Any, Optional
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

#: The repo's existing email check (moved from ``GMailer/send_org_emails.py``).
EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")

_CORPORATE_SUFFIXES = {"inc", "llc", "ltd", "corp", "co", "the"}
_TRACKING_PREFIXES = ("utm_",)
_TRACKING_KEYS = {"fbclid", "gclid", "mc_cid", "mc_eid", "ref"}


def html_unescape(value: Any) -> str:
    """Unescape HTML entities found in sheet exports.

    >>> html_unescape("Ben &amp; Jerry&#39;s")
    "Ben & Jerry's"
    """
    if value is None:
        return ""
    return html.unescape(str(value))


def normalize_email(value: Any) -> str:
    """Return a lower-cased, trimmed email or ``""`` when invalid.

    >>> normalize_email(" Diane.Jacobsen@parivedasolutions.com ")
    'diane.jacobsen@parivedasolutions.com'
    >>> normalize_email("Name <a@b.com>")
    'a@b.com'
    >>> normalize_email("1B4YouiAPKy_kRUdYcjxtpPk7zKpdURdoSncXSNjIFc0")
    ''
    """
    if value is None:
        return ""
    text = html_unescape(value).strip()
    if not text:
        return ""
    lower = text.lower()
    if lower.startswith("mailto:"):
        text = text[7:].strip()
    # Unwrap ``Name <address>`` / ``<address>``.
    if "<" in text and ">" in text:
        inside = text[text.rfind("<") + 1 : text.rfind(">")].strip()
        if inside:
            text = inside
    text = text.strip().strip("\"'").strip()
    text = text.rstrip(".,;:")
    text = text.strip().lower()
    return text if EMAIL_RE.match(text) else ""


def is_valid_email(value: Any) -> bool:
    """True when *value* normalizes to a valid address."""
    return bool(normalize_email(value))


def normalize_domain(value: Any) -> str:
    """Return a bare, lower-case hostname (no scheme/``www``/path/port).

    >>> normalize_domain("http://www.TIG.com/Path/")
    'tig.com'
    >>> normalize_domain("person@Example.COM")
    'example.com'
    """
    if value is None:
        return ""
    text = html_unescape(value).strip().strip(".,;:")
    if not text:
        return ""
    if "@" in text and "://" not in text:
        text = text.rsplit("@", 1)[1]
        return text.strip().strip(".").lower() if EMAIL_RE.match("x@" + text) else ""
    candidate = text if "://" in text else "//" + text
    try:
        host = urlsplit(candidate).hostname or ""
    except ValueError:
        return ""
    return host.strip().strip(".").lower().removeprefix("www.")


def normalize_name(value: Any) -> str:
    """Normalize an organization or person name for matching only.

    Punctuation is removed, text is NFKC/collapsed/lower-cased and trailing
    corporate suffixes are dropped.  Spelling is **never** corrected.

    >>> normalize_name("Belevue College")
    'belevue college'
    >>> normalize_name("Filter Digital, Inc.")
    'filter digital'
    """
    if value is None:
        return ""
    text = unicodedata.normalize("NFKC", html_unescape(value))
    text = re.sub(r"[\.,'\"()&]", " ", text)
    text = re.sub(r"\s+", " ", text).strip().lower()
    if not text:
        return ""
    words = text.split(" ")
    while len(words) > 1 and words[-1] in _CORPORATE_SUFFIXES:
        words.pop()
    return " ".join(words)


def normalize_phone(value: Any) -> dict[str, str]:
    """Return ``{"e164": "+1…", "raw": "original"}``.

    Ten digits get ``+1``; an eleven-digit number starting with ``1`` loses the
    leading ``1``.  Anything else is prefixed with ``+`` and kept as digits.

    >>> normalize_phone("(206) 555-0100")
    {'e164': '+12065550100', 'raw': '(206) 555-0100'}
    """
    raw = "" if value is None else str(value).strip()
    digits = re.sub(r"\D", "", raw)
    if not digits:
        return {"e164": "", "raw": raw}
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    if len(digits) == 10:
        return {"e164": "+1" + digits, "raw": raw}
    return {"e164": "+" + digits, "raw": raw}


def normalize_url(value: Any) -> str:
    """Normalize a URL for dedupe: lower-case host, no ``www``, no tracking.

    ``http`` and ``https`` are treated as the same form because sponsorship
    forms are frequently re-published under either scheme (PRD 28's dedupe
    contract).  Trailing slashes, fragments and tracking parameters are removed.

    >>> normalize_url("http://x.com/f/")
    'https://x.com/f'
    >>> normalize_url("https://X.com/f?utm_source=a")
    'https://x.com/f'
    """
    if value is None:
        return ""
    text = html_unescape(value).strip().strip(".,;:")
    if not text:
        return ""
    if "://" not in text:
        if "." not in text.split("/")[0]:
            return text.lower()
        text = "https://" + text
    try:
        parts = urlsplit(text)
    except ValueError:
        return text.lower()
    scheme = parts.scheme.lower()
    if scheme in ("http", "https"):
        scheme = "https"
    host = (parts.hostname or "").lower().strip(".")
    host = host.removeprefix("www.")
    if not host:
        return text.lower()
    netloc = host
    try:
        if parts.port and not (
            (scheme == "https" and parts.port == 443)
            or (scheme == "http" and parts.port == 80)
        ):
            netloc = f"{host}:{parts.port}"
    except ValueError:
        netloc = host
    path = parts.path or ""
    if path.endswith("/"):
        path = path.rstrip("/")
    query_pairs = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if not k.lower().startswith(_TRACKING_PREFIXES) and k.lower() not in _TRACKING_KEYS
    ]
    query = urlencode(query_pairs)
    return urlunsplit((scheme, netloc, path, query, ""))


def parse_datetime(value: Any) -> Optional[datetime]:
    """Parse a spreadsheet/ISO date into a timezone-aware UTC datetime.

    Naive values are interpreted as UTC.  Unparseable values return ``None``.

    >>> parse_datetime("2026-09-12 11:34").isoformat()
    '2026-09-12T11:34:00+00:00'
    >>> parse_datetime("2026-09-07T05:36:59.435035+00:00").year
    2026
    """
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(
            timezone.utc
        )
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day, tzinfo=timezone.utc)
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(value, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    text = str(value).strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    formats = (
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%Y-%m-%d",
        "%m/%d/%Y %H:%M",
        "%m/%d/%Y",
    )
    parsed: Optional[datetime] = None
    for fmt in formats:
        try:
            parsed = datetime.strptime(text, fmt)
            break
        except ValueError:
            continue
    if parsed is None:
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return None
    return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(
        timezone.utc
    )


def to_int(value: Any) -> Optional[int]:
    """Convert sheet text to an int; blanks become ``None``.

    >>> to_int("0")
    0
    >>> to_int(" 1,234 ")
    1234
    >>> to_int("") is None
    True
    """
    if value is None:
        return None
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    text = str(value).strip().replace(",", "").replace("$", "")
    if not text:
        return None
    try:
        return int(text)
    except ValueError:
        try:
            return int(float(text))
        except ValueError:
            return None


def org_dedupe_key(
    kind: str, name: Any, domain: Any = None, city: Any = None
) -> str:
    """Deterministic organization key: domain when available, else name+city.

    >>> org_dedupe_key("venue", "The Hall", domain="http://www.Hall.com/x")
    'venue|hall.com'
    >>> org_dedupe_key("college", "UW", city="Seattle")
    'college|uw|seattle'
    """
    clean_domain = normalize_domain(domain)
    if clean_domain:
        return f"{kind}|{clean_domain}"
    return f"{kind}|{normalize_name(name)}|{normalize_name(city)}"


def person_dedupe_key(name: Any, email: Any = None, phone: Any = None) -> str:
    """Deterministic person key: name plus the first email or phone.

    >>> person_dedupe_key("Ada Lovelace", "Ada@Example.com")
    'ada lovelace|ada@example.com'
    """
    email_norm = normalize_email(email)
    phone_norm = normalize_phone(phone)["e164"]
    return f"{normalize_name(name)}|{email_norm or phone_norm}"


def legacy_event_key(campaign_slug: str, channel: str, email: Any) -> str:
    """The event key used for imported (undated) ledger rows.

    >>> legacy_event_key("alumni-2026", "email", "A@B.com")
    'legacy|alumni-2026|email|a@b.com'
    """
    return f"legacy|{campaign_slug}|{channel}|{normalize_email(email)}"


def slugify(value: Any) -> str:
    """URL-safe slug used for tracked links and channel ids."""
    text = unicodedata.normalize("NFKD", html_unescape(value))
    text = text.encode("ascii", "ignore").decode("ascii").lower()
    text = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    return re.sub(r"-{2,}", "-", text)
