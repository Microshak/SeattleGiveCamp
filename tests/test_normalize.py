"""Tests for the seven normalization rules (no database)."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from sgc.normalize import (
    html_unescape,
    is_valid_email,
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


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("Diane.Jacobsen@parivedasolutions.com ", "diane.jacobsen@parivedasolutions.com"),
        ("Name <a@b.com>", "a@b.com"),
        ("mailto:A@B.co", "a@b.co"),
        ("a@b.com.", "a@b.com"),
        ("a@b.com,", "a@b.com"),
        ("  A@B.COM  ", "a@b.com"),
        ('"a@b.com"', "a@b.com"),
        ("1B4YouiAPKy_kRUdYcjxtpPk7zKpdURdoSncXSNjIFc0", ""),
        ("not an email", ""),
        ("", ""),
        (None, ""),
    ],
)
def test_normalize_email(raw, expected):
    assert normalize_email(raw) == expected


def test_is_valid_email():
    assert is_valid_email("a@b.com")
    assert not is_valid_email("a@b")
    assert not is_valid_email("1B4You")


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("http://www.TIG.com/Path/", "tig.com"),
        ("https://sub.example.co.uk:8443/x?y=1", "sub.example.co.uk"),
        ("person@Example.COM", "example.com"),
        ("WWW.Example.COM.", "example.com"),
        ("", ""),
    ],
)
def test_normalize_domain(raw, expected):
    assert normalize_domain(raw) == expected


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("Belevue College", "belevue college"),
        ("Filter Digital, Inc.", "filter digital"),
        ("Acme LLC", "acme"),
        ("The Co", "the"),
        ("  Ada   Lovelace  ", "ada lovelace"),
        ("O&#39;Reilly &amp; Sons", "o reilly sons"),
        ("", ""),
    ],
)
def test_normalize_name(raw, expected):
    assert normalize_name(raw) == expected


@pytest.mark.parametrize(
    "raw,e164",
    [
        ("(206) 555-0100", "+12065550100"),
        ("206-555-0100", "+12065550100"),
        ("1 206 555 0100", "+12065550100"),
        ("+1 (206) 555-0100", "+12065550100"),
        ("", ""),
    ],
)
def test_normalize_phone(raw, e164):
    result = normalize_phone(raw)
    assert result["e164"] == e164
    assert result["raw"] == raw


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("http://x.com/f/", "https://x.com/f"),
        ("https://X.com/f", "https://x.com/f"),
        ("https://x.com/f?utm_source=a", "https://x.com/f"),
        ("https://x.com/f?b=2&a=1", "https://x.com/f?b=2&a=1"),
        ("https://x.com/f#frag", "https://x.com/f"),
        ("", ""),
    ],
)
def test_normalize_url(raw, expected):
    assert normalize_url(raw) == expected


def test_normalize_url_forms_collapse():
    variants = [
        "http://x.com/f/",
        "https://X.com/f",
        "https://x.com/f?utm_source=a",
    ]
    assert len({normalize_url(v) for v in variants}) == 1


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("2026-09-12 11:34", datetime(2026, 9, 12, 11, 34, tzinfo=timezone.utc)),
        (
            "2026-09-07T05:36:59.435035+00:00",
            datetime(2026, 9, 7, 5, 36, 59, 435035, tzinfo=timezone.utc),
        ),
        ("2026-09-07T05:36:59Z", datetime(2026, 9, 7, 5, 36, 59, tzinfo=timezone.utc)),
        ("2026-09-12", datetime(2026, 9, 12, tzinfo=timezone.utc)),
        ("", None),
        ("not a date", None),
    ],
)
def test_parse_datetime(raw, expected):
    assert parse_datetime(raw) == expected


def test_parse_datetime_preserves_offset_as_utc():
    parsed = parse_datetime("2026-09-07T05:36:59+02:00")
    assert parsed == datetime(2026, 9, 7, 3, 36, 59, tzinfo=timezone.utc)


@pytest.mark.parametrize(
    "raw,expected",
    [("0", 0), (" 1,234 ", 1234), ("", None), (None, None), ("3.9", 3), ("$5", 5)],
)
def test_to_int(raw, expected):
    assert to_int(raw) == expected


def test_keys():
    assert org_dedupe_key("venue", "The Hall", domain="http://www.Hall.com/x") == "venue|hall.com"
    assert org_dedupe_key("college", "UW", city="Seattle") == "college|uw|seattle"
    assert person_dedupe_key("Ada Lovelace", "Ada@Example.com") == "ada lovelace|ada@example.com"
    assert legacy_event_key("alumni-2026", "email", "A@B.com") == "legacy|alumni-2026|email|a@b.com"


def test_slugify_and_unescape():
    assert slugify("Seattle Foundation!") == "seattle-foundation"
    assert html_unescape("Ben &amp; Jerry&#39;s") == "Ben & Jerry's"
