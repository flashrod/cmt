"""Deterministic rule checks for one application.

These checks are the only source of `pass`, `fail` and `unclear` results. They
never call a model and never read the clock: everything is judged on the as-of
date passed in. Each function returns a RuleCheck so the pipeline can write one
row per area and check without any extra formatting logic.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from pipeline.loader import Application
from pipeline.timeutil import (
    WeeklyWindow,
    add_years_clamped,
    best_overlap_minutes,
    completed_years,
    get_timezone,
    parse_date,
    parse_weekly_window,
    reference_monday_for,
)

VALID_RESULTS = ("pass", "fail", "unclear")

# The order checks appear in for one area, used for deterministic CSV sorting.
CHECK_ORDER = {
    "area_open": 0,
    "age": 1,
    "induction": 2,
    "availability": 3,
}

MINIMUM_OVERLAP_MINUTES = 60
MAX_PLAUSIBLE_AGE = 120


class AreasError(ValueError):
    """Raised when areas.json cannot be used; this is a fatal setup problem."""


@dataclass(frozen=True)
class Area:
    """One work area and the rules that apply to it."""

    area_id: str
    name: str
    min_age: int | None
    guardian_below: int | None
    induction: str | None
    open_slots: tuple[WeeklyWindow, ...]
    status: str


@dataclass(frozen=True)
class AreasConfig:
    """The parsed areas.json plus the time zone its slots are written in."""

    areas: dict[str, Area]
    slot_timezone: ZoneInfo
    slot_timezone_name: str


@dataclass(frozen=True)
class RuleCheck:
    """One row of rule_checks.csv."""

    application_id: str
    area_id: str
    check: str
    result: str
    detail: str


def load_areas(path: Path) -> AreasConfig:
    """Read areas.json and turn it into Area objects.

    A missing or unreadable file is fatal: without area rules there is nothing
    sensible to check. Individual malformed area entries are skipped, and
    missing optional keys become None so the checks can report `unclear`
    instead of crashing.
    """

    path = Path(path)
    try:
        with path.open("r", encoding="utf-8-sig") as handle:
            raw = json.load(handle)
    except FileNotFoundError as exc:
        raise AreasError(f"areas file not found: {path}") from exc
    except OSError as exc:
        raise AreasError(f"cannot read areas file {path}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise AreasError(f"areas file {path} is not valid JSON: {exc}") from exc

    if not isinstance(raw, dict):
        raise AreasError(f"areas file {path} must contain a JSON object")

    entries = raw.get("areas")
    if not isinstance(entries, list):
        raise AreasError(f"areas file {path} has no 'areas' list")

    timezone_name = raw.get("slot_timezone", "Asia/Kolkata")
    slot_timezone = get_timezone(timezone_name)
    if slot_timezone is None:
        raise AreasError(
            f"areas file {path} has an invalid slot_timezone: {timezone_name!r}"
        )
    zone_name = str(timezone_name).strip()

    areas: dict[str, Area] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        area_id = entry.get("area_id")
        if not isinstance(area_id, str) or not area_id.strip():
            continue

        key = area_id.strip().lower()
        status_value = entry.get("status")
        status = (
            status_value.strip().lower()
            if isinstance(status_value, str)
            else ""
        )
        area = Area(
            area_id=area_id.strip(),
            name=_optional_string(entry.get("name")) or area_id.strip(),
            min_age=_optional_int(entry.get("min_age")),
            guardian_below=_optional_int(entry.get("guardian_below")),
            induction=_optional_string(entry.get("induction")),
            open_slots=_parse_slots(entry.get("open_slots"), zone_name),
            status=status,
        )
        # First definition wins, so a duplicated area id does not change the
        # result halfway through a run.
        areas.setdefault(key, area)

    return AreasConfig(
        areas=areas,
        slot_timezone=slot_timezone,
        slot_timezone_name=zone_name,
    )


def run_rule_checks(
    application: Application,
    config: AreasConfig,
    as_of: date,
) -> list[RuleCheck]:
    """Return every rule row for one current application.

    A closed or unknown area produces only its area_open row; the other three
    checks would be meaningless and are deliberately skipped.
    """

    checks: list[RuleCheck] = []
    for area_id in application.data.get("requested_areas", []):
        area = config.areas.get(area_id)
        if area is None:
            checks.append(
                RuleCheck(
                    application_id=application.application_id,
                    area_id=area_id,
                    check="area_open",
                    result="unclear",
                    detail="unknown area id",
                )
            )
            continue

        open_check = _check_area_open(application, area)
        checks.append(open_check)
        if open_check.result != "pass":
            continue

        checks.append(_check_age(application, area, as_of))
        checks.append(_check_induction(application, area, as_of))
        checks.append(_check_availability(application, area, config, as_of))

    return checks


def _check_area_open(application: Application, area: Area) -> RuleCheck:
    """Check only the area's status, without judging the applicant."""

    if area.status == "open":
        result = "pass"
        detail = "status open"
    elif not area.status:
        result = "fail"
        detail = "status missing"
    else:
        result = "fail"
        detail = f"status {area.status}"

    return RuleCheck(
        application_id=application.application_id,
        area_id=area.area_id.lower(),
        check="area_open",
        result=result,
        detail=detail,
    )


def _check_age(application: Application, area: Area, as_of: date) -> RuleCheck:
    """Check minimum age and, below the guardian threshold, a named guardian."""

    applicant = _applicant(application)
    raw_dob = applicant.get("date_of_birth")
    stated_age = applicant.get("stated_age")

    dob = parse_date(raw_dob)
    if dob is None:
        result, detail = _missing_or_bad_dob(raw_dob, stated_age)
        return _age_check(application, area, result, detail)

    if dob > as_of:
        return _age_check(
            application,
            area,
            "unclear",
            f"date_of_birth {dob.isoformat()} is in the future",
        )

    age = completed_years(dob, as_of)
    if age > MAX_PLAUSIBLE_AGE:
        return _age_check(
            application,
            area,
            "unclear",
            f"date_of_birth {dob.isoformat()} gives an implausible age {age}",
        )

    if isinstance(stated_age, int) and not isinstance(stated_age, bool):
        if abs(age - stated_age) > 1:
            return _age_check(
                application,
                area,
                "unclear",
                f"age {age} on {as_of.isoformat()}; stated_age {stated_age}",
            )
    elif stated_age is not None:
        return _age_check(
            application,
            area,
            "unclear",
            f"age {age} on {as_of.isoformat()}; "
            f"stated_age {stated_age!r} is not a number",
        )

    if area.min_age is None:
        return _age_check(
            application,
            area,
            "unclear",
            f"age {age} on {as_of.isoformat()}; min_age not defined",
        )

    if age < area.min_age:
        return _age_check(
            application,
            area,
            "fail",
            f"age {age} on {as_of.isoformat()}; min_age {area.min_age}",
        )

    if area.guardian_below is not None and age < area.guardian_below:
        if _has_named_guardian(application.data):
            return _age_check(
                application,
                area,
                "pass",
                f"age {age} on {as_of.isoformat()}; "
                f"min_age {area.min_age}; "
                f"guardian_below {area.guardian_below}; guardian named",
            )
        return _age_check(
            application,
            area,
            "fail",
            f"age {age} on {as_of.isoformat()}; "
            f"min_age {area.min_age}; "
            f"guardian_below {area.guardian_below}; no guardian named",
        )

    return _age_check(
        application,
        area,
        "pass",
        f"age {age} on {as_of.isoformat()}; min_age {area.min_age}",
    )


def _check_induction(
    application: Application, area: Area, as_of: date
) -> RuleCheck:
    """Check for a valid induction on record, valid for twelve months."""

    if not area.induction:
        return _induction_check(
            application, area, "pass", "no induction required"
        )

    required = area.induction
    entries = application.data.get("inductions")
    if not isinstance(entries, list):
        entries = []

    required_key = _normalise_label(required)
    matching = [
        entry
        for entry in entries
        if isinstance(entry, dict)
        and _normalise_label(entry.get("induction")) == required_key
    ]

    if not matching:
        return _induction_check(
            application,
            area,
            "fail",
            f"no {required} induction on record",
        )

    completed_dates: list[date] = []
    skipped = 0
    for entry in matching:
        parsed = parse_date(entry.get("completed_on"))
        if parsed is None:
            skipped += 1
        else:
            completed_dates.append(parsed)

    if not completed_dates:
        return _induction_check(
            application,
            area,
            "unclear",
            f"{required} on record but completed_on is missing or unparseable",
        )

    latest = max(completed_dates)
    suffix = (
        f"; {skipped} entr{'y' if skipped == 1 else 'ies'} "
        "skipped with no usable date"
        if skipped
        else ""
    )

    if latest > as_of:
        return _induction_check(
            application,
            area,
            "unclear",
            f"{required} completed {latest.isoformat()} is in the future{suffix}",
        )

    expiry = add_years_clamped(latest, 1)
    if as_of >= expiry:
        return _induction_check(
            application,
            area,
            "fail",
            f"{required} completed {latest.isoformat()}; "
            f"expired on {expiry.isoformat()}{suffix}",
        )

    return _induction_check(
        application,
        area,
        "pass",
        f"{required} completed {latest.isoformat()}; "
        f"valid until {expiry.isoformat()}{suffix}",
    )


def _check_availability(
    application: Application,
    area: Area,
    config: AreasConfig,
    as_of: date,
) -> RuleCheck:
    """Check for one window/slot pair with at least sixty minutes of overlap."""

    availability = application.data.get("availability")
    if not isinstance(availability, dict):
        availability = {}

    timezone_name = availability.get("timezone")
    if not isinstance(timezone_name, str) or not timezone_name.strip():
        return _availability_check(
            application, area, "unclear", "timezone missing"
        )

    applicant_zone = get_timezone(timezone_name)
    if applicant_zone is None:
        return _availability_check(
            application,
            area,
            "unclear",
            f"timezone {timezone_name!r} is not a valid IANA name",
        )
    zone_name = timezone_name.strip()

    raw_windows = availability.get("windows")
    if not isinstance(raw_windows, list):
        raw_windows = []

    windows: list[WeeklyWindow] = []
    skipped = 0
    for item in raw_windows:
        if not isinstance(item, dict):
            skipped += 1
            continue
        window = parse_weekly_window(
            item.get("day"),
            item.get("from"),
            item.get("to"),
            zone_name,
        )
        if window is None:
            skipped += 1
        else:
            windows.append(window)

    if not windows:
        detail = "no valid availability windows"
        if skipped:
            detail += f"; skipped {skipped} invalid window(s)"
        return _availability_check(application, area, "unclear", detail)

    if not area.open_slots:
        return _availability_check(
            application, area, "fail", "no open slots defined"
        )

    best_minutes, best_window, best_slot = best_overlap_minutes(
        windows,
        applicant_zone,
        list(area.open_slots),
        config.slot_timezone,
        reference_monday_for(as_of),
    )

    suffix = f"; skipped {skipped} invalid window(s)" if skipped else ""

    if best_minutes >= MINIMUM_OVERLAP_MINUTES and best_window and best_slot:
        detail = (
            f"{best_window.label()} overlaps {best_slot.label()} "
            f"({best_minutes} min){suffix}"
        )
        return _availability_check(application, area, "pass", detail)

    return _availability_check(
        application,
        area,
        "fail",
        f"best overlap {best_minutes} min{suffix}",
    )


def _applicant(application: Application) -> dict[str, Any]:
    """Return the applicant object, or an empty one if it is malformed."""

    applicant = application.data.get("applicant")
    return applicant if isinstance(applicant, dict) else {}


def _has_named_guardian(data: dict[str, Any]) -> bool:
    """Return True only when the top-level guardian has a non-blank name."""

    guardian = data.get("guardian")
    if not isinstance(guardian, dict):
        return False
    name = guardian.get("name")
    return isinstance(name, str) and bool(name.strip())


def _missing_or_bad_dob(
    raw_dob: object, stated_age: object
) -> tuple[str, str]:
    """Build the result and detail when date_of_birth cannot be used."""

    stated = (
        f"; stated_age {stated_age}" if stated_age is not None else ""
    )
    if raw_dob is None or (isinstance(raw_dob, str) and not raw_dob.strip()):
        return "unclear", f"date_of_birth missing{stated}"
    return "unclear", f"date_of_birth {raw_dob!r} is unparseable{stated}"


def _age_check(
    application: Application, area: Area, result: str, detail: str
) -> RuleCheck:
    """Assemble an age row so each branch stays short."""

    return RuleCheck(
        application_id=application.application_id,
        area_id=area.area_id.lower(),
        check="age",
        result=result,
        detail=detail,
    )


def _induction_check(
    application: Application, area: Area, result: str, detail: str
) -> RuleCheck:
    """Assemble an induction row so each branch stays short."""

    return RuleCheck(
        application_id=application.application_id,
        area_id=area.area_id.lower(),
        check="induction",
        result=result,
        detail=detail,
    )


def _availability_check(
    application: Application, area: Area, result: str, detail: str
) -> RuleCheck:
    """Assemble an availability row so each branch stays short."""

    return RuleCheck(
        application_id=application.application_id,
        area_id=area.area_id.lower(),
        check="availability",
        result=result,
        detail=detail,
    )


def _normalise_label(value: object) -> str:
    """Compare induction codes case-insensitively, ignoring padding."""

    return value.strip().casefold() if isinstance(value, str) else ""


def _optional_string(value: object) -> str | None:
    """Return a trimmed non-blank string, or None."""

    if not isinstance(value, str) or not value.strip():
        return None
    return value.strip()


def _optional_int(value: object) -> int | None:
    """Return an integer from an int or a digit string, or None."""

    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def _parse_slots(
    value: object, zone_name: str
) -> tuple[WeeklyWindow, ...]:
    """Parse [[day, from, to], ...] into windows, skipping malformed slots."""

    if not isinstance(value, list):
        return ()

    slots: list[WeeklyWindow] = []
    for item in value:
        if not isinstance(item, (list, tuple)) or len(item) < 3:
            continue
        slot = parse_weekly_window(item[0], item[1], item[2], zone_name)
        if slot is not None:
            slots.append(slot)
    return tuple(slots)
