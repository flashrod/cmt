"""Tests for the deterministic rule checks and areas.json loading."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from pipeline.loader import Application
from pipeline.rules import (
    Area,
    AreasConfig,
    AreasError,
    RuleCheck,
    load_areas,
    run_rule_checks,
)
from pipeline.timeutil import get_timezone, parse_weekly_window

AS_OF = date(2026, 12, 1)


def make_slots(pairs: tuple[tuple[str, str, str], ...]) -> tuple:
    """Parse (day, from, to) triples into weekly windows."""

    slots = []
    for day, start, end in pairs:
        slot = parse_weekly_window(day, start, end, "Asia/Kolkata")
        assert slot is not None
        slots.append(slot)
    return tuple(slots)


def make_area(
    area_id: str = "ELEC",
    min_age: int | None = 12,
    guardian_below: int | None = 16,
    induction: str | None = "IND-ELEC",
    slots: tuple[tuple[str, str, str], ...] = (("Mon", "17:00", "20:00"),),
    status: str = "open",
) -> Area:
    """Build an Area for a focused rule test."""

    return Area(
        area_id=area_id,
        name=area_id,
        min_age=min_age,
        guardian_below=guardian_below,
        induction=induction,
        open_slots=make_slots(slots),
        status=status,
    )


def make_config(*areas: Area) -> AreasConfig:
    """Build an AreasConfig from the supplied areas."""

    zone = get_timezone("Asia/Kolkata")
    assert zone is not None
    return AreasConfig(
        areas={area.area_id.lower(): area for area in areas},
        slot_timezone=zone,
        slot_timezone_name="Asia/Kolkata",
    )


def make_application(
    application_id: str = "APP-1",
    line_number: int = 1,
    dob: str | None = "2000-01-01",
    stated_age: object = None,
    guardian: object = None,
    areas: tuple[str, ...] = ("elec",),
    timezone: str | None = "Asia/Kolkata",
    windows: tuple[tuple[object, object, object], ...] = (
        ("Mon", "17:00", "20:00"),
    ),
    inductions: tuple[dict[str, object], ...] = (),
) -> Application:
    """Build a current application without reading the real data."""

    applicant: dict[str, object] = {
        "name": "Test Person",
        "email": "test@example.com",
        "phone": "",
    }
    if dob is not None:
        applicant["date_of_birth"] = dob
    if stated_age is not None:
        applicant["stated_age"] = stated_age

    window_items = [
        {"day": day, "from": start, "to": end}
        for day, start, end in windows
    ]

    return Application(
        line_number=line_number,
        application_id=application_id,
        data={
            "application_id": application_id,
            "applicant": applicant,
            "guardian": guardian,
            "requested_areas": list(areas),
            "availability": {
                "timezone": timezone,
                "windows": window_items,
                "notes": "",
            },
            "inductions": list(inductions),
            "experience": "I solder.",
            "project_idea": "A lamp.",
        },
    )


def find(checks: list[RuleCheck], area_id: str, check: str) -> RuleCheck:
    """Return the one row for an area and check name."""

    matches = [
        row
        for row in checks
        if row.area_id == area_id and row.check == check
    ]
    assert len(matches) == 1, f"expected one {area_id}/{check} row, got {matches}"
    return matches[0]


def test_open_area_produces_exactly_four_rows() -> None:
    application = make_application()
    checks = run_rule_checks(application, make_config(make_area()), AS_OF)

    assert [row.check for row in checks] == [
        "area_open",
        "age",
        "induction",
        "availability",
    ]
    assert all(row.result in ("pass", "fail", "unclear") for row in checks)


def test_unknown_area_produces_only_an_unclear_area_open_row() -> None:
    application = make_application(areas=("robotics",))
    checks = run_rule_checks(application, make_config(make_area()), AS_OF)

    assert len(checks) == 1
    assert checks[0].check == "area_open"
    assert checks[0].result == "unclear"
    assert checks[0].detail == "unknown area id"


def test_closed_area_produces_only_a_failing_area_open_row() -> None:
    application = make_application(areas=("laser",))
    config = make_config(make_area(area_id="LASER", status="closed"))
    checks = run_rule_checks(application, config, AS_OF)

    assert len(checks) == 1
    assert checks[0].check == "area_open"
    assert checks[0].result == "fail"
    assert checks[0].detail == "status closed"


def test_area_with_missing_status_fails_with_a_clear_detail() -> None:
    application = make_application()
    config = make_config(make_area(status=""))
    checks = run_rule_checks(application, config, AS_OF)

    assert len(checks) == 1
    assert checks[0].result == "fail"
    assert checks[0].detail == "status missing"


def test_age_on_the_birthday_passes_and_the_day_before_fails() -> None:
    area = make_area(min_age=16, guardian_below=16, induction="IND-ELEC")
    config = make_config(area)

    on_birthday = make_application(dob="2010-12-01")
    day_before = make_application(application_id="APP-2", dob="2010-12-02")

    assert find(run_rule_checks(on_birthday, config, AS_OF), "elec", "age").result == "pass"
    assert find(run_rule_checks(day_before, config, AS_OF), "elec", "age").result == "fail"


def test_age_failure_detail_includes_the_numbers_used() -> None:
    application = make_application(dob="2011-06-01")

    row = find(
        run_rule_checks(application, make_config(make_area(min_age=16)), AS_OF),
        "elec",
        "age",
    )

    assert row.result == "fail"
    assert "age 15 on 2026-12-01" in row.detail
    assert "min_age 16" in row.detail


def test_named_guardian_passes_but_absent_or_blank_guardian_fails() -> None:
    area = make_area(min_age=12, guardian_below=16)
    config = make_config(area)
    application = make_application(dob="2012-01-01")  # age 14

    named = make_application(
        dob="2012-01-01", guardian={"name": "A Parent", "phone": "70000 00000"}
    )
    absent = make_application(dob="2012-01-01", guardian=None)
    blank = make_application(
        dob="2012-01-01", guardian={"name": "   ", "phone": "70000 00000"}
    )

    assert find(run_rule_checks(named, config, AS_OF), "elec", "age").result == "pass"
    assert find(run_rule_checks(absent, config, AS_OF), "elec", "age").result == "fail"
    assert find(run_rule_checks(blank, config, AS_OF), "elec", "age").result == "fail"
    assert "guardian named" in find(
        run_rule_checks(named, config, AS_OF), "elec", "age"
    ).detail
    assert "no guardian named" in find(
        run_rule_checks(absent, config, AS_OF), "elec", "age"
    ).detail
    assert application.application_id == "APP-1"


def test_stated_age_within_one_year_is_tolerated_but_a_bigger_gap_is_unclear() -> None:
    area = make_area(min_age=16, guardian_below=18)
    config = make_config(area)
    dob = "2008-06-01"  # age 18 on 2026-12-01

    within_one = make_application(dob=dob, stated_age=17)
    conflict = make_application(dob=dob, stated_age=15)

    assert find(run_rule_checks(within_one, config, AS_OF), "elec", "age").result == "pass"
    row = find(run_rule_checks(conflict, config, AS_OF), "elec", "age")
    assert row.result == "unclear"
    assert "age 18" in row.detail
    assert "stated_age 15" in row.detail


def test_missing_bad_or_future_date_of_birth_is_unclear() -> None:
    config = make_config(make_area())

    missing = make_application(dob=None, stated_age=19)
    bad = make_application(dob="not-a-date")
    future = make_application(dob="2030-01-01")
    implausible = make_application(dob="1850-01-01")

    missing_row = find(run_rule_checks(missing, config, AS_OF), "elec", "age")
    assert missing_row.result == "unclear"
    assert "date_of_birth missing" in missing_row.detail
    assert "stated_age 19" in missing_row.detail

    assert find(run_rule_checks(bad, config, AS_OF), "elec", "age").result == "unclear"
    assert find(run_rule_checks(future, config, AS_OF), "elec", "age").result == "unclear"
    assert find(run_rule_checks(implausible, config, AS_OF), "elec", "age").result == "unclear"


def test_stated_age_alone_never_passes() -> None:
    application = make_application(dob=None, stated_age=25)

    row = find(
        run_rule_checks(application, make_config(make_area()), AS_OF),
        "elec",
        "age",
    )

    assert row.result == "unclear"


def test_induction_expires_on_the_twelve_month_anniversary() -> None:
    area = make_area(induction="IND-ELEC", min_age=12, guardian_below=16)
    config = make_config(area)

    exactly = make_application(
        inductions=(
            {"induction": "IND-ELEC", "completed_on": "2025-12-01"},
        )
    )
    one_day_earlier = make_application(
        inductions=(
            {"induction": "IND-ELEC", "completed_on": "2025-12-02"},
        )
    )
    one_day_later = make_application(
        inductions=(
            {"induction": "IND-ELEC", "completed_on": "2025-11-30"},
        )
    )

    boundary_row = find(run_rule_checks(exactly, config, AS_OF), "elec", "induction")
    assert boundary_row.result == "fail"
    assert "expired on 2026-12-01" in boundary_row.detail

    assert find(
        run_rule_checks(one_day_earlier, config, AS_OF), "elec", "induction"
    ).result == "pass"
    assert find(
        run_rule_checks(one_day_later, config, AS_OF), "elec", "induction"
    ).result == "fail"


def test_leap_day_induction_expiry_clamps_to_28_february() -> None:
    application = make_application(
        inductions=(
            {"induction": "IND-ELEC", "completed_on": "2024-02-29"},
        )
    )
    row = find(
        run_rule_checks(application, make_config(make_area()), date(2025, 2, 28)),
        "elec",
        "induction",
    )

    assert row.result == "fail"
    assert "expired on 2025-02-28" in row.detail


def test_induction_most_recent_completion_is_used() -> None:
    application = make_application(
        inductions=(
            {"induction": "IND-ELEC", "completed_on": "2024-01-01"},
            {"induction": " ind-elec ", "completed_on": "2026-01-01"},
        )
    )

    row = find(
        run_rule_checks(application, make_config(make_area()), AS_OF),
        "elec",
        "induction",
    )

    assert row.result == "pass"
    assert "2026-01-01" in row.detail


def test_missing_future_or_unparseable_induction_dates_are_unclear() -> None:
    area = make_area(induction="IND-ELEC")
    config = make_config(area)

    missing = make_application(
        inductions=({"induction": "IND-ELEC", "completed_on": None},)
    )
    future = make_application(
        inductions=(
            {"induction": "IND-ELEC", "completed_on": "2027-01-01"},
        )
    )

    assert find(run_rule_checks(missing, config, AS_OF), "elec", "induction").result == "unclear"
    assert find(run_rule_checks(future, config, AS_OF), "elec", "induction").result == "unclear"


def test_no_matching_induction_fails_and_no_required_induction_passes() -> None:
    config = make_config(make_area(induction="IND-ELEC"))
    application = make_application(
        inductions=({"induction": "IND-WOOD", "completed_on": "2026-01-01"},)
    )

    row = find(run_rule_checks(application, config, AS_OF), "elec", "induction")
    assert row.result == "fail"
    assert "no IND-ELEC induction on record" in row.detail

    no_requirement = make_config(make_area(induction=None))
    pass_row = find(
        run_rule_checks(
            make_application(application_id="APP-2"), no_requirement, AS_OF
        ),
        "elec",
        "induction",
    )
    assert pass_row.result == "pass"
    assert pass_row.detail == "no induction required"


def test_missing_or_invalid_timezone_is_unclear() -> None:
    config = make_config(make_area())

    missing = make_application(timezone=None)
    invalid = make_application(timezone="Mars/Olympus")

    missing_row = find(
        run_rule_checks(missing, config, AS_OF), "elec", "availability"
    )
    assert missing_row.result == "unclear"
    assert missing_row.detail == "timezone missing"

    invalid_row = find(
        run_rule_checks(invalid, config, AS_OF), "elec", "availability"
    )
    assert invalid_row.result == "unclear"
    assert "not a valid IANA name" in invalid_row.detail


def test_no_valid_windows_is_unclear_and_reports_skipped_count() -> None:
    config = make_config(make_area())
    application = make_application(
        windows=(("Funday", "17:00", "18:00"), ("Mon", "bad", "18:00"))
    )

    row = find(run_rule_checks(application, config, AS_OF), "elec", "availability")

    assert row.result == "unclear"
    assert "no valid availability windows" in row.detail
    assert "skipped 2 invalid window(s)" in row.detail


def test_availability_exactly_sixty_minutes_passes() -> None:
    config = make_config(make_area(slots=(("Mon", "17:00", "18:00"),)))
    application = make_application(windows=(("Mon", "17:00", "18:00"),))

    row = find(run_rule_checks(application, config, AS_OF), "elec", "availability")

    assert row.result == "pass"
    assert "60 min" in row.detail


def test_availability_fifty_nine_minutes_fails_with_best_overlap() -> None:
    config = make_config(make_area(slots=(("Mon", "17:01", "18:01"),)))
    application = make_application(windows=(("Mon", "17:00", "18:00"),))

    row = find(run_rule_checks(application, config, AS_OF), "elec", "availability")

    assert row.result == "fail"
    assert row.detail == "best overlap 59 min"


def test_availability_uses_the_best_single_pair_not_a_sum() -> None:
    config = make_config(
        make_area(slots=(("Mon", "17:00", "17:30"), ("Tue", "17:00", "17:30")))
    )
    application = make_application(
        windows=(("Mon", "17:00", "17:30"), ("Tue", "17:00", "17:30"))
    )

    row = find(run_rule_checks(application, config, AS_OF), "elec", "availability")

    assert row.result == "fail"
    assert row.detail == "best overlap 30 min"


def test_area_without_open_slots_fails_availability() -> None:
    config = make_config(make_area(slots=()))
    application = make_application()

    row = find(run_rule_checks(application, config, AS_OF), "elec", "availability")

    assert row.result == "fail"
    assert row.detail == "no open slots defined"


def test_load_areas_reads_the_expected_shape(tmp_path: Path) -> None:
    path = tmp_path / "areas.json"
    path.write_text(
        json.dumps(
            {
                "as_of": "2026-12-01",
                "slot_timezone": "Asia/Kolkata",
                "areas": [
                    {
                        "area_id": "WOOD",
                        "name": "Woodshop",
                        "min_age": 16,
                        "guardian_below": 18,
                        "induction": "IND-WOOD",
                        "open_slots": [["Tue", "18:00", "21:00"]],
                        "capacity": 8,
                        "status": "open",
                        "extra_key": "ignored",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    config = load_areas(path)

    area = config.areas["wood"]
    assert area.name == "Woodshop"
    assert area.min_age == 16
    assert area.guardian_below == 18
    assert area.induction == "IND-WOOD"
    assert area.status == "open"
    assert len(area.open_slots) == 1
    assert config.slot_timezone_name == "Asia/Kolkata"


def test_load_areas_treats_missing_optional_keys_as_absent(
    tmp_path: Path,
) -> None:
    path = tmp_path / "areas.json"
    path.write_text(
        json.dumps({"areas": [{"area_id": "NEW"}]}), encoding="utf-8"
    )

    config = load_areas(path)

    area = config.areas["new"]
    assert area.min_age is None
    assert area.guardian_below is None
    assert area.induction is None
    assert area.open_slots == ()
    assert area.status == ""


def test_load_areas_skips_malformed_entries_and_keeps_the_first_duplicate(
    tmp_path: Path,
) -> None:
    path = tmp_path / "areas.json"
    path.write_text(
        json.dumps(
            {
                "areas": [
                    "not an object",
                    {"name": "No id"},
                    {"area_id": "WOOD", "min_age": 16, "status": "open"},
                    {"area_id": "wood", "min_age": 99, "status": "closed"},
                ]
            }
        ),
        encoding="utf-8",
    )

    config = load_areas(path)

    assert list(config.areas) == ["wood"]
    assert config.areas["wood"].min_age == 16


def test_load_areas_missing_file_is_a_clear_error(tmp_path: Path) -> None:
    with pytest.raises(AreasError, match="not found"):
        load_areas(tmp_path / "missing.json")


def test_load_areas_bad_json_is_a_clear_error(tmp_path: Path) -> None:
    path = tmp_path / "areas.json"
    path.write_text("{not json", encoding="utf-8")

    with pytest.raises(AreasError, match="not valid JSON"):
        load_areas(path)


def test_load_areas_without_areas_list_is_a_clear_error(
    tmp_path: Path,
) -> None:
    path = tmp_path / "areas.json"
    path.write_text(json.dumps({"areas": "nope"}), encoding="utf-8")

    with pytest.raises(AreasError, match="no 'areas' list"):
        load_areas(path)


def test_load_areas_with_invalid_slot_timezone_is_a_clear_error(
    tmp_path: Path,
) -> None:
    path = tmp_path / "areas.json"
    path.write_text(
        json.dumps({"slot_timezone": "Mars/Olympus", "areas": []}),
        encoding="utf-8",
    )

    with pytest.raises(AreasError, match="invalid slot_timezone"):
        load_areas(path)
