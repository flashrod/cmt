"""Tests for the pure time and availability helpers."""

from __future__ import annotations

from datetime import date, datetime, timezone

from pipeline.timeutil import (
    WeeklyWindow,
    add_years_clamped,
    best_overlap_minutes,
    completed_years,
    get_timezone,
    parse_clock_minutes,
    parse_date,
    parse_iso_datetime_utc,
    parse_weekday,
    parse_weekly_window,
    reference_monday_for,
    window_interval_on,
)


def make_window(
    day: str, start: str, end: str, zone: str = "Asia/Kolkata"
) -> WeeklyWindow:
    """Build a window or fail the test with a clear message."""

    window = parse_weekly_window(day, start, end, zone)
    assert window is not None, f"could not parse {day} {start}-{end}"
    return window


def make_slot(day: str, start: str, end: str, zone: str = "Asia/Kolkata") -> WeeklyWindow:
    """Build an area slot, which uses the same window shape."""

    return make_window(day, start, end, zone)


def overlap(
    windows: list[WeeklyWindow],
    slots: list[WeeklyWindow],
    window_zone: str = "Asia/Kolkata",
    slot_zone: str = "Asia/Kolkata",
    reference: date = date(2026, 11, 30),
) -> int:
    """Return the best overlap using valid ZoneInfo objects."""

    window_zone_info = get_timezone(window_zone)
    slot_zone_info = get_timezone(slot_zone)
    assert window_zone_info is not None
    assert slot_zone_info is not None
    minutes, _, _ = best_overlap_minutes(
        windows, window_zone_info, slots, slot_zone_info, reference
    )
    return minutes


def test_parse_weekday_tolerates_case_abbreviations_and_periods() -> None:
    assert parse_weekday("mon") == 0
    assert parse_weekday("MONDAY") == 0
    assert parse_weekday(" Tuesday ") == 1
    assert parse_weekday("Tues.") == 1
    assert parse_weekday("WEDS") == 2
    assert parse_weekday("Thurs") == 3
    assert parse_weekday("sun") == 6
    assert parse_weekday("Funday") is None
    assert parse_weekday(None) is None


def test_parse_clock_accepts_short_times_am_pm_and_24_00() -> None:
    assert parse_clock_minutes("09:00") == 9 * 60
    assert parse_clock_minutes("9:05") == 9 * 60 + 5
    assert parse_clock_minutes("17:30") == 17 * 60 + 30
    assert parse_clock_minutes("9am") == 9 * 60
    assert parse_clock_minutes("9:30 PM") == 21 * 60 + 30
    assert parse_clock_minutes("12am") == 0
    assert parse_clock_minutes("12pm") == 12 * 60
    assert parse_clock_minutes("24:00") == 24 * 60
    assert parse_clock_minutes("24:30") is None
    assert parse_clock_minutes("25:00") is None
    assert parse_clock_minutes("9:75") is None
    assert parse_clock_minutes("evening") is None
    assert parse_clock_minutes(None) is None


def test_parse_weekly_window_crosses_midnight() -> None:
    window = make_window("Sat", "23:00", "01:00")

    assert window.start_minute == 23 * 60
    assert window.end_minute == 25 * 60
    assert window.label() == "Sat 23:00-01:00 (+1 day) Asia/Kolkata"


def test_parse_weekly_window_treats_equal_times_as_24_hours() -> None:
    window = make_window("Mon", "09:00", "09:00")

    assert window.end_minute - window.start_minute == 24 * 60


def test_parse_weekly_window_rejects_a_start_at_24_00() -> None:
    assert parse_weekly_window("Mon", "24:00", "01:00", "Asia/Kolkata") is None


def test_parse_iso_datetime_converts_offsets_to_utc() -> None:
    parsed = parse_iso_datetime_utc("2026-11-01T10:00:00+05:30")

    assert parsed == datetime(2026, 11, 1, 4, 30, tzinfo=timezone.utc)


def test_parse_iso_datetime_accepts_z() -> None:
    parsed = parse_iso_datetime_utc("2026-11-01T10:00:00Z")

    assert parsed == datetime(2026, 11, 1, 10, 0, tzinfo=timezone.utc)


def test_parse_iso_datetime_rejects_missing_offset() -> None:
    assert parse_iso_datetime_utc("2026-11-01T10:00:00") is None
    assert parse_iso_datetime_utc("not a timestamp") is None
    assert parse_iso_datetime_utc(None) is None


def test_parse_date_accepts_iso_date_and_datetime() -> None:
    assert parse_date("2026-12-01") == date(2026, 12, 1)
    assert parse_date("2026-12-01T10:00:00+05:30") == date(2026, 12, 1)
    assert parse_date("01/12/2026") is None
    assert parse_date("") is None
    assert parse_date(None) is None


def test_get_timezone_rejects_invalid_names() -> None:
    assert get_timezone("Asia/Kolkata") is not None
    assert get_timezone("Mars/Olympus") is None
    assert get_timezone("") is None
    assert get_timezone(None) is None


def test_reference_monday_is_the_monday_of_that_week() -> None:
    assert reference_monday_for(date(2026, 12, 1)) == date(2026, 11, 30)


def test_age_on_birthday_and_the_day_before() -> None:
    born = date(2008, 4, 9)

    assert completed_years(born, date(2025, 4, 9)) == 17
    assert completed_years(born, date(2025, 4, 8)) == 16
    assert completed_years(born, date(2026, 4, 9)) == 18


def test_leap_day_birthday_is_1_march_in_non_leap_years() -> None:
    born = date(2008, 2, 29)

    assert completed_years(born, date(2026, 2, 28)) == 17
    assert completed_years(born, date(2026, 3, 1)) == 18


def test_add_years_clamps_leap_day() -> None:
    assert add_years_clamped(date(2024, 2, 29), 1) == date(2025, 2, 28)
    assert add_years_clamped(date(2026, 3, 17), 1) == date(2027, 3, 17)


def test_overlap_zero_when_windows_only_touch() -> None:
    assert overlap([make_window("Mon", "17:00", "18:00")], [make_slot("Mon", "18:00", "19:00")]) == 0


def test_overlap_59_60_and_61_minutes() -> None:
    window = [make_window("Mon", "17:00", "18:00")]

    assert overlap(window, [make_slot("Mon", "17:01", "18:01")]) == 59
    assert overlap(window, [make_slot("Mon", "17:00", "18:00")]) == 60
    assert overlap(
        [make_window("Mon", "17:00", "18:01")],
        [make_slot("Mon", "16:59", "18:02")],
    ) == 61


def test_overlap_across_midnight() -> None:
    minutes = overlap(
        [make_window("Sat", "23:00", "01:00")],
        [make_slot("Sun", "00:00", "02:00")],
    )

    assert minutes == 60


def test_sunday_night_window_meets_monday_morning_slot() -> None:
    minutes = overlap(
        [make_window("Sun", "23:00", "01:30")],
        [make_slot("Mon", "00:30", "02:00")],
    )

    assert minutes == 60


def test_overlap_between_far_apart_zones() -> None:
    # 22:00-00:00 in Kolkata (+05:30) is 16:30-18:30 UTC.
    # 16:30-17:30 in London in December (GMT) is 16:30-17:30 UTC.
    minutes = overlap(
        [make_window("Mon", "22:00", "00:00", "Asia/Kolkata")],
        [make_slot("Mon", "16:30", "17:30", "Europe/London")],
        window_zone="Asia/Kolkata",
        slot_zone="Europe/London",
    )

    assert minutes == 60


def test_overlap_across_a_dst_transition_uses_absolute_time() -> None:
    # UK clocks jump from 01:00 GMT to 02:00 BST on Sunday 29 March 2026.
    # A 01:00-03:00 local window is only one real hour long, not two.
    zone = get_timezone("Europe/London")
    assert zone is not None
    window = make_window("Sun", "01:00", "03:00", "Europe/London")

    normal_start, normal_end = window_interval_on(
        window, zone, date(2026, 3, 22)
    )
    transition_start, transition_end = window_interval_on(
        window, zone, date(2026, 3, 29)
    )

    assert (normal_end - normal_start).total_seconds() == 2 * 60 * 60
    assert (transition_end - transition_start).total_seconds() == 60 * 60


def test_best_pair_is_chosen_not_the_sum_of_pairs() -> None:
    windows = [
        make_window("Mon", "17:00", "17:30"),
        make_window("Tue", "17:00", "17:30"),
    ]
    slots = [make_slot("Mon", "17:00", "17:30")]

    # Only the Monday pair overlaps; the Tuesday window adds nothing.
    assert overlap(windows, slots) == 30
