"""Time, date and weekday helpers shared by dedupe and rule checks.

Everything here is pure: no file access, no network, no clock. The reference
date always comes from the caller, so a run is reproducible. Availability is
compared on a concrete week so that time zones and daylight-saving changes have
a real offset to work with.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Iterable, Sequence
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

# How many days either side of the reference Monday we materialise. One day
# before covers a Sunday-night window from the previous week meeting a Monday
# slot; a full week after covers a Sunday-night window meeting next Monday.
_DAYS_BEFORE_REFERENCE = 1
_DAYS_AFTER_REFERENCE = 7

_WEEKDAYS = {
    "monday": 0,
    "mon": 0,
    "tuesday": 1,
    "tue": 1,
    "tues": 1,
    "wednesday": 2,
    "wed": 2,
    "weds": 2,
    "thursday": 3,
    "thu": 3,
    "thur": 3,
    "thurs": 3,
    "friday": 4,
    "fri": 4,
    "saturday": 5,
    "sat": 5,
    "sunday": 6,
    "sun": 6,
}

_WEEKDAY_NAMES = (
    "Mon",
    "Tue",
    "Wed",
    "Thu",
    "Fri",
    "Sat",
    "Sun",
)

_CLOCK_RE = re.compile(r"^(\d{1,2}):(\d{2})$")
_AMPM_RE = re.compile(r"^(\d{1,2})(?::(\d{2}))?(am|pm)$")


def parse_iso_datetime_utc(value: object) -> datetime | None:
    """Parse an ISO 8601 timestamp into UTC, or return None.

    A timestamp without an offset is rejected rather than assumed to be UTC.
    Comparing "latest submission" across mixed offsets is only safe when every
    value states its offset.
    """

    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed.astimezone(timezone.utc)


def parse_date(value: object) -> date | None:
    """Parse a plain ISO date, also accepting an ISO datetime's date part."""

    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    try:
        return date.fromisoformat(text)
    except ValueError:
        pass
    if "T" in text or " " in text:
        try:
            return datetime.fromisoformat(text.replace("Z", "+00:00")).date()
        except ValueError:
            return None
    return None


def parse_weekday(value: object) -> int | None:
    """Return Monday=0 .. Sunday=6, tolerating case, spaces and abbreviations."""

    if not isinstance(value, str):
        return None
    text = value.strip().lower().rstrip(".")
    return _WEEKDAYS.get(text)


def parse_clock_minutes(value: object) -> int | None:
    """Return minutes from midnight, accepting HH:MM, 9am and 24:00.

    `24:00` is the one value that may exceed 23:59 and means the end of the
    day. Any other hour above 23 is invalid.
    """

    if not isinstance(value, str):
        return None
    text = value.strip().lower().replace(" ", "").replace(".", "")

    if text == "24:00":
        return 24 * 60

    match = _CLOCK_RE.match(text)
    if match is not None:
        hour = int(match.group(1))
        minute = int(match.group(2))
        if hour > 23 or minute > 59:
            return None
        return hour * 60 + minute

    match = _AMPM_RE.match(text)
    if match is not None:
        hour = int(match.group(1))
        minute = int(match.group(2) or 0)
        if hour < 1 or hour > 12 or minute > 59:
            return None
        if match.group(3) == "am":
            hour = 0 if hour == 12 else hour
        else:
            hour = 12 if hour == 12 else hour + 12
        return hour * 60 + minute

    return None


def completed_years(date_of_birth: date, on: date) -> int:
    """Return completed years on `on`, using 1 March for a 29 February birthday.

    A person born on 29 February has no birthday in a non-leap year. Treating
    it as 1 March keeps the rule deterministic and means they turn a year older
    one day later than the calendar date would suggest.
    """

    try:
        birthday_this_year = date_of_birth.replace(year=on.year)
    except ValueError:
        # Only 29 February can fail to exist in the target year.
        birthday_this_year = date(on.year, 3, 1)
    return on.year - date_of_birth.year - (1 if on < birthday_this_year else 0)


def add_years_clamped(value: date, years: int) -> date:
    """Add whole years, clamping a 29 February anniversary to 28 February."""

    try:
        return value.replace(year=value.year + years)
    except ValueError:
        return date(value.year + years, 2, 28)


def get_timezone(name: object) -> ZoneInfo | None:
    """Return a ZoneInfo for an IANA name, or None when it is missing/invalid."""

    if not isinstance(name, str) or not name.strip():
        return None
    try:
        return ZoneInfo(name.strip())
    except (ZoneInfoNotFoundError, ValueError):
        return None


def reference_monday_for(as_of: date) -> date:
    """Return the Monday of the week containing `as_of`."""

    return as_of - timedelta(days=as_of.weekday())


@dataclass(frozen=True)
class WeeklyWindow:
    """A recurring weekly window, with minutes measured from midnight.

    `end_minute` may be larger than 1440 when the window crosses midnight.
    """

    day: int
    start_minute: int
    end_minute: int
    zone_name: str

    def label(self) -> str:
        """Return a short human-readable form, e.g. `Sat 23:00-01:00 (+1 day)`."""

        end_of_day = self.end_minute % (24 * 60)
        crossed = " (+1 day)" if self.end_minute > 24 * 60 else ""
        return (
            f"{_WEEKDAY_NAMES[self.day]} "
            f"{_format_minutes(self.start_minute)}-"
            f"{_format_minutes(end_of_day)}{crossed} "
            f"{self.zone_name}"
        )


def parse_weekly_window(
    day_value: object,
    from_value: object,
    to_value: object,
    zone_name: str,
) -> WeeklyWindow | None:
    """Parse one day/from/to triple, returning None when it is unusable.

    `to <= from` means the window runs past midnight. Equal times therefore
    describe a full 24-hour window.
    """

    day = parse_weekday(day_value)
    start = parse_clock_minutes(from_value)
    end = parse_clock_minutes(to_value)

    if day is None or start is None or end is None:
        return None
    if start >= 24 * 60:
        return None
    if end <= start:
        end += 24 * 60

    return WeeklyWindow(
        day=day,
        start_minute=start,
        end_minute=end,
        zone_name=zone_name,
    )


def best_overlap_minutes(
    windows: Sequence[WeeklyWindow],
    window_zone: ZoneInfo,
    slots: Sequence[WeeklyWindow],
    slot_zone: ZoneInfo,
    reference_monday: date,
) -> tuple[int, WeeklyWindow | None, WeeklyWindow | None]:
    """Return the largest single-pair overlap in whole minutes.

    Every weekly window is materialised on real dates around the reference
    week and compared in absolute time, so a window in one time zone and a slot
    in another are compared correctly. A single pair must reach the threshold;
    overlaps from several pairs are never added together.
    """

    window_intervals = _intervals(windows, window_zone, reference_monday)
    slot_intervals = _intervals(slots, slot_zone, reference_monday)

    best_minutes = 0
    best_pair: tuple[WeeklyWindow, WeeklyWindow] | None = None

    for window_start, window_end, window in window_intervals:
        for slot_start, slot_end, slot in slot_intervals:
            overlap = _overlap_seconds(
                window_start, window_end, slot_start, slot_end
            )
            minutes = int(overlap // 60)
            if minutes > best_minutes:
                best_minutes = minutes
                best_pair = (window, slot)

    if best_pair is None:
        return 0, None, None
    return best_minutes, best_pair[0], best_pair[1]


def _intervals(
    windows: Iterable[WeeklyWindow],
    zone: ZoneInfo,
    reference_monday: date,
) -> list[tuple[datetime, datetime, WeeklyWindow]]:
    """Materialise recurring windows as concrete aware datetimes."""

    intervals: list[tuple[datetime, datetime, WeeklyWindow]] = []
    first_day = reference_monday - timedelta(days=_DAYS_BEFORE_REFERENCE)
    total_days = _DAYS_BEFORE_REFERENCE + 1 + _DAYS_AFTER_REFERENCE

    for window in windows:
        for offset in range(total_days):
            local_date = first_day + timedelta(days=offset)
            if local_date.weekday() != window.day:
                continue
            start, end = window_interval_on(window, zone, local_date)
            intervals.append((start, end, window))
    return intervals


def window_interval_on(
    window: WeeklyWindow,
    zone: ZoneInfo,
    local_date: date,
) -> tuple[datetime, datetime]:
    """Materialise one weekly window on a specific local date.

    The wall-clock times are kept as written, then converted to UTC. Returning
    UTC instants matters: subtracting two datetimes that share a tzinfo object
    compares wall-clock fields and would hide a daylight-saving change. A
    01:00-03:00 window on the UK spring-forward day is one real hour, not two.
    """

    start = _local_datetime(local_date, window.start_minute, zone)
    end = _local_datetime(local_date, window.end_minute, zone)
    return start.astimezone(timezone.utc), end.astimezone(timezone.utc)


def _local_datetime(local_date: date, minutes: int, zone: ZoneInfo) -> datetime:
    """Build an aware datetime from a local date and minutes-from-midnight."""

    extra_days, minute_of_day = divmod(minutes, 24 * 60)
    target_date = local_date + timedelta(days=extra_days)
    return datetime.combine(
        target_date,
        time(hour=minute_of_day // 60, minute=minute_of_day % 60),
        tzinfo=zone,
    )


def _overlap_seconds(
    first_start: datetime,
    first_end: datetime,
    second_start: datetime,
    second_end: datetime,
) -> float:
    """Return the overlap of two intervals in seconds, never negative."""

    latest_start = max(first_start, second_start)
    earliest_end = min(first_end, second_end)
    return max(0.0, (earliest_end - latest_start).total_seconds())


def _format_minutes(minutes: int) -> str:
    """Format minutes-from-midnight as HH:MM."""

    return f"{minutes // 60:02d}:{minutes % 60:02d}"
