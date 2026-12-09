"""PRD 45 · template checks.

Pure functions over ``(html, subject)``; no files, database or network.  These
are the six checks the template tab renders under the preview.
"""

from __future__ import annotations

from sgc.template_checks import (
    KNOWN_FIELDS,
    check_template,
    count_level,
)

GOOD = """<!DOCTYPE html>
<html>
<body>
<p>Hi {{first_name}},</p>
<p><strong>When:</strong> {{event_dates}}<br>
   <strong>Where:</strong> {{venue_line}}</p>
<p><a href="{{signup_link}}">Confirm you're coming</a></p>
<p><a href="{{unsubscribe_url}}">Unsubscribe</a></p>
</body>
</html>"""


def levels(checks):
    return [check["level"] for check in checks]


def messages(checks):
    return "\n".join(check["message"] for check in checks)


def test_a_good_template_has_no_errors():
    checks = check_template(GOOD, "Come volunteer")
    assert levels(checks)[:4] == ["ok", "ok", "ok", "ok"]
    assert count_level(checks, "error") == 0
    # Plain-text is the one honest warning when no companion text exists.
    assert levels(checks)[4] == "warn"
    assert len(checks) == 6


def test_every_check_is_a_level_and_a_message():
    checks = check_template(GOOD, "")
    assert all(set(check) == {"level", "message"} for check in checks)
    assert all(check["level"] in ("ok", "warn", "error") for check in checks)
    assert all(check["message"] for check in checks)


def test_known_fields_are_the_eight_the_prd_lists():
    assert KNOWN_FIELDS == (
        "first_name",
        "org_name",
        "event_dates",
        "venue_line",
        "signup_link",
        "donate_link",
        "ask_amount",
        "unsubscribe_url",
    )


def test_a_literal_address_is_an_error_naming_the_line():
    bad = GOOD.replace("{{venue_line}}", "123 Main Street")
    checks = check_template(bad, "")
    venue = checks[0]
    assert venue["level"] == "error"
    assert "Line 6" in venue["message"]
    assert "123 Main Street" in venue["message"]
    assert "{{venue_line}}" in venue["message"]


def test_a_building_name_is_caught_as_a_typed_venue():
    bad = GOOD.replace("{{venue_line}}", "Microsoft Building 122")
    checks = check_template(bad, "")
    assert checks[0]["level"] == "error"
    assert "Building 122" in checks[0]["message"]


def test_the_literal_year_in_the_head_is_an_error():
    bad = GOOD.replace("<body>", "<title>GiveCamp 2026</title><body>")
    checks = check_template(bad, "")
    assert checks[1]["level"] == "error"
    assert "2026" in checks[1]["message"]
    assert "Line 3" in checks[1]["message"]


def test_a_literal_month_is_an_error_naming_the_line():
    bad = GOOD.replace("{{event_dates}}", "October 16th")
    checks = check_template(bad, "")
    assert checks[1]["level"] == "error"
    assert "October" in checks[1]["message"]


def test_missing_unsubscribe_is_an_error():
    bad = GOOD.replace(
        '<p><a href="{{unsubscribe_url}}">Unsubscribe</a></p>', ""
    )
    checks = check_template(bad, "")
    assert checks[2]["level"] == "error"
    assert "{{unsubscribe_url}}" in checks[2]["message"]


def test_an_unknown_field_is_an_error_and_is_listed_by_name():
    bad = GOOD.replace("{{first_name}}", "{{frist_name}}")
    checks = check_template(bad, "")
    unknown = checks[3]
    assert unknown["level"] == "error"
    assert "{{frist_name}}" in unknown["message"]


def test_the_subject_is_scanned_for_unknown_fields_too():
    checks = check_template(GOOD, "Hi {{frist_name}}")
    assert checks[3]["level"] == "error"
    assert "{{frist_name}}" in checks[3]["message"]


def test_plain_text_is_a_warning_until_a_companion_body_exists():
    assert check_template(GOOD, "")[4]["level"] == "warn"
    with_text = check_template(GOOD, "", plain_text="Hi, When: ...")
    assert with_text[4]["level"] == "ok"


def test_money_ask_without_an_ein_line_warns():
    ask = GOOD.replace(
        "</body>",
        '<p>Please donate to support the event.</p></body>',
    )
    checks = check_template(ask, "")
    assert checks[5]["level"] == "warn"
    assert "EIN" in checks[5]["message"]

    with_ein = ask.replace(
        "</body>",
        "<p>Seattle GiveCamp is a 501(c)(3); EIN 47-2723225.</p></body>",
    )
    assert check_template(with_ein, "")[5]["level"] == "ok"


def test_no_money_ask_needs_no_ein_line():
    assert check_template(GOOD, "")[5]["level"] == "ok"
    assert "No donation ask" in check_template(GOOD, "")[5]["message"]


def test_checks_are_deterministic_and_in_the_prd_order():
    first = check_template(GOOD, "")
    second = check_template(GOOD, "")
    assert first == second
    assert [check["level"] for check in first] == [
        check["level"] for check in check_template(GOOD, "")
    ]
    text = messages(first)
    assert text.index("{{venue_line}}") < text.index("{{event_dates}}")
    assert text.index("{{event_dates}}") < text.index("Unsubscribe")
