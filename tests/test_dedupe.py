"""Tests for repeat-applicant grouping and latest-submission selection."""

from __future__ import annotations

from pipeline.dedupe import (
    dedupe_applications,
    identity_key,
    normalise_phone,
)
from pipeline.loader import Application


def make_application(
    application_id: str,
    line_number: int,
    name: str = "Test Person",
    date_of_birth: str | None = "2000-01-01",
    email: str = "",
    phone: str = "",
    submitted_at: str | None = "2026-11-01T10:00:00+05:30",
) -> Application:
    """Build one loaded application without touching the real data."""

    applicant: dict[str, object] = {
        "name": name,
        "email": email,
        "phone": phone,
    }
    if date_of_birth is not None:
        applicant["date_of_birth"] = date_of_birth

    return Application(
        line_number=line_number,
        application_id=application_id,
        data={
            "application_id": application_id,
            "applicant": applicant,
            "submitted_at": submitted_at,
        },
    )


def test_same_name_and_dob_merges_and_utc_time_picks_the_latest() -> None:
    earlier = make_application(
        "APP-A",
        line_number=1,
        email="first@example.com",
        submitted_at="2026-11-01T10:00:00+05:30",  # 04:30 UTC
    )
    later = make_application(
        "APP-B",
        line_number=2,
        email="SECOND@example.com",
        submitted_at="2026-11-01T00:00:00-05:00",  # 05:00 UTC
    )

    current, superseded = dedupe_applications([earlier, later])

    assert [app.application_id for app in current] == ["APP-B"]
    assert [(row.application_id, row.replaced_by) for row in superseded] == [
        ("APP-A", "APP-B")
    ]


def test_name_and_dob_take_priority_over_a_shared_guardian_email() -> None:
    sibling_one = make_application(
        "APP-A",
        line_number=1,
        name="Asha Kulkarni",
        date_of_birth="2010-05-04",
        email="kulkarni.family@example.net",
    )
    sibling_two = make_application(
        "APP-B",
        line_number=2,
        name="Rohan Kulkarni",
        date_of_birth="2013-08-19",
        email="kulkarni.family@example.net",
    )

    current, superseded = dedupe_applications([sibling_one, sibling_two])

    assert {app.application_id for app in current} == {"APP-A", "APP-B"}
    assert superseded == []


def test_name_case_spacing_and_zero_width_characters_still_merge() -> None:
    first = make_application(
        "APP-A", line_number=1, name="Zoya  Menon", email="zoya@example.com"
    )
    second = make_application(
        "APP-B",
        line_number=2,
        name="ZOYA MENON",
        email="zoya@example.com\u200b",
    )

    current, superseded = dedupe_applications([first, second])

    assert [app.application_id for app in current] == ["APP-B"]
    assert len(superseded) == 1


def test_same_utc_timestamp_uses_the_later_line_as_tie_break() -> None:
    earlier_line = make_application(
        "APP-Z", line_number=5, submitted_at="2026-11-01T10:00:00+05:30"
    )
    later_line = make_application(
        "APP-A", line_number=9, submitted_at="2026-11-01T04:30:00Z"
    )

    current, superseded = dedupe_applications([earlier_line, later_line])

    assert [app.application_id for app in current] == ["APP-A"]
    assert superseded[0].application_id == "APP-Z"


def test_unparseable_timestamp_cannot_beat_a_parseable_one() -> None:
    readable = make_application(
        "APP-A", line_number=1, submitted_at="2024-01-01T00:00:00Z"
    )
    broken = make_application("APP-B", line_number=2, submitted_at="sometime")

    current, superseded = dedupe_applications([readable, broken])

    assert [app.application_id for app in current] == ["APP-A"]
    assert superseded[0].application_id == "APP-B"
    assert any("cannot be ranked by recency" in text for text in broken.warnings)


def test_all_unreadable_timestamps_still_pick_the_later_line() -> None:
    first = make_application("APP-A", line_number=1, submitted_at=None)
    second = make_application("APP-B", line_number=2, submitted_at="not a date")

    current, superseded = dedupe_applications([first, second])

    assert [app.application_id for app in current] == ["APP-B"]
    assert superseded[0].application_id == "APP-A"


def test_two_earlier_submissions_both_point_at_the_final_one() -> None:
    oldest = make_application(
        "APP-1", line_number=1, submitted_at="2026-11-01T10:00:00+05:30"
    )
    middle = make_application(
        "APP-2", line_number=2, submitted_at="2026-11-02T10:00:00+05:30"
    )
    newest = make_application(
        "APP-3", line_number=3, submitted_at="2026-11-03T10:00:00+05:30"
    )

    current, superseded = dedupe_applications([middle, oldest, newest])

    assert [app.application_id for app in current] == ["APP-3"]
    assert [(row.application_id, row.replaced_by) for row in superseded] == [
        ("APP-1", "APP-3"),
        ("APP-2", "APP-3"),
    ]


def test_email_fallback_when_date_of_birth_is_missing() -> None:
    first = make_application(
        "APP-A",
        line_number=1,
        date_of_birth=None,
        email="Person@Example.com",
        submitted_at="2026-11-01T00:00:00Z",
    )
    second = make_application(
        "APP-B",
        line_number=2,
        date_of_birth=None,
        email="person@example.com ",
        submitted_at="2026-11-02T00:00:00Z",
    )

    current, _ = dedupe_applications([first, second])

    assert [app.application_id for app in current] == ["APP-B"]


def test_phone_fallback_normalises_country_code_and_leading_zero() -> None:
    first = make_application(
        "APP-A",
        line_number=1,
        date_of_birth=None,
        phone="+91 98765 43210",
        submitted_at="2026-11-01T00:00:00Z",
    )
    second = make_application(
        "APP-B",
        line_number=2,
        date_of_birth=None,
        phone="098765-43210",
        submitted_at="2026-11-02T00:00:00Z",
    )

    current, _ = dedupe_applications([first, second])

    assert [app.application_id for app in current] == ["APP-B"]


def test_phone_helpers_agree() -> None:
    assert normalise_phone("+91 98765 43210") == "9876543210"
    assert normalise_phone("0091-98765-43210") == "9876543210"
    assert normalise_phone("098765 43210") == "9876543210"
    assert normalise_phone("9876543210") == "9876543210"
    assert normalise_phone("12345") == ""
    assert normalise_phone(None) == ""


def test_different_people_sharing_an_email_are_not_merged() -> None:
    first = make_application(
        "APP-A",
        line_number=1,
        name="Parent One",
        date_of_birth="1980-01-01",
        email="family@example.com",
    )
    second = make_application(
        "APP-B",
        line_number=2,
        name="Child One",
        date_of_birth="2012-01-01",
        email="family@example.com",
    )

    current, _ = dedupe_applications([first, second])

    assert {app.application_id for app in current} == {"APP-A", "APP-B"}


def test_identity_key_priority_order() -> None:
    full = {
        "application_id": "APP-A",
        "applicant": {
            "name": "Test Person",
            "date_of_birth": "2000-01-01",
            "email": "test@example.com",
            "phone": "9876543210",
        },
    }
    email_only = {
        "application_id": "APP-B",
        "applicant": {
            "name": "Test Person",
            "email": "test@example.com",
            "phone": "9876543210",
        },
    }
    phone_only = {
        "application_id": "APP-C",
        "applicant": {"name": "Test Person", "phone": "9876543210"},
    }
    nothing_usable = {
        "application_id": "APP-D",
        "applicant": {"name": "Test Person"},
    }

    assert identity_key(full) == ("name+dob", "test person", "2000-01-01")
    assert identity_key(email_only) == ("email", "test@example.com")
    assert identity_key(phone_only) == ("phone", "9876543210")
    assert identity_key(nothing_usable) == ("application_id", "APP-D")
