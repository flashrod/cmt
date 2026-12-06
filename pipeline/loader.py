"""Read, validate and lightly normalise application lines.

The goal is to keep one bad physical line from stopping the run.  Every line
becomes either an Application or a RejectedLine with a stable reason code.
Optional fields are allowed to be missing or malformed here; the rule checks
will treat those cases as "unclear" later.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class Application:
    """A validated application plus the physical line it came from."""

    line_number: int
    application_id: str
    data: dict[str, Any]
    warnings: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class RejectedLine:
    """A physical line that could not be used as an application."""

    line_number: int
    application_id: str
    reason: str


def load_applications(path: Path) -> tuple[list[Application], list[RejectedLine]]:
    """Load one JSON object per physical line, validating each line separately."""

    applications: list[Application] = []
    rejected: list[RejectedLine] = []
    seen_ids: dict[str, int] = {}

    # utf-8-sig removes a leading BOM if one is present.  errors="replace"
    # keeps one bad byte from killing the whole run; json.loads will then
    # reject that line if the replacement makes it invalid JSON.
    with Path(path).open(
        "r", encoding="utf-8-sig", errors="replace", newline=""
    ) as handle:
        for line_number, raw_line in enumerate(handle, start=1):
            line = raw_line.strip()
            if not line:
                rejected.append(
                    RejectedLine(line_number, "", "invalid_json: blank line")
                )
                continue

            try:
                parsed = json.loads(line)
            except json.JSONDecodeError as exc:
                rejected.append(
                    RejectedLine(
                        line_number,
                        "",
                        f"invalid_json: {exc.msg} at column {exc.colno}",
                    )
                )
                continue

            try:
                if not isinstance(parsed, dict):
                    rejected.append(
                        RejectedLine(
                            line_number,
                            "",
                            "not_an_object: expected a JSON object, "
                            f"got {_type_name(parsed)}",
                        )
                    )
                    continue

                application_id, reason = _extract_application_id(parsed)
                if reason is not None:
                    rejected.append(RejectedLine(line_number, "", reason))
                    continue

                areas, reason = _validate_required_fields(parsed)
                if reason is not None:
                    rejected.append(
                        RejectedLine(line_number, application_id or "", reason)
                    )
                    continue

                # Only valid lines reserve an id.  That means a malformed or
                # otherwise invalid line cannot make a later valid line look
                # like a duplicate.
                if application_id in seen_ids:
                    first_line = seen_ids[application_id]
                    rejected.append(
                        RejectedLine(
                            line_number,
                            application_id,
                            "duplicate_application_id: first seen on line "
                            f"{first_line}",
                        )
                    )
                    continue

                seen_ids[application_id] = line_number
                warnings: list[str] = []
                data = _normalise_application(
                    parsed, application_id, areas, warnings
                )
                applications.append(
                    Application(
                        line_number=line_number,
                        application_id=application_id,
                        data=data,
                        warnings=warnings,
                    )
                )
            except Exception as exc:  # catch-all: one line must never stop the run
                rejected.append(
                    RejectedLine(
                        line_number,
                        "",
                        "bad_field_type: unexpected "
                        f"{type(exc).__name__}: {exc}",
                    )
                )

    return applications, rejected


def _type_name(value: Any) -> str:
    """Return a short, readable type name for a JSON value."""

    if value is None:
        return "null"
    return type(value).__name__


def _extract_application_id(raw: dict[str, Any]) -> tuple[str | None, str | None]:
    """Return a trimmed application id, or a rejection reason."""

    value = raw.get("application_id")
    if value is None:
        return None, "missing_application_id: application_id is missing"
    if isinstance(value, bool):
        return None, (
            "bad_field_type: application_id must be a string or integer, "
            "got bool"
        )
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None, "missing_application_id: application_id is blank"
        return text, None
    if isinstance(value, int):
        return str(value), None
    return None, (
        "bad_field_type: application_id must be a string or integer, "
        f"got {_type_name(value)}"
    )


def _validate_required_fields(
    raw: dict[str, Any],
) -> tuple[list[str] | None, str | None]:
    """Check name, contact and requested areas, returning usable area ids."""

    applicant = raw.get("applicant")
    if not isinstance(applicant, dict):
        return None, (
            "bad_field_type: applicant must be an object, "
            f"got {_type_name(applicant)}"
        )

    reason = _check_name(applicant)
    if reason is not None:
        return None, reason

    reason = _check_contact(applicant)
    if reason is not None:
        return None, reason

    return _extract_areas(raw)


def _check_name(applicant: dict[str, Any]) -> str | None:
    """Return a reason if applicant.name is missing, blank or not a string."""

    name = applicant.get("name")
    if name is None:
        return "missing_name: applicant.name is missing"
    if not isinstance(name, str):
        return (
            "bad_field_type: applicant.name must be a string, "
            f"got {_type_name(name)}"
        )
    if not name.strip():
        return "missing_name: applicant.name is blank"
    return None


def _check_contact(applicant: dict[str, Any]) -> str | None:
    """Return a reason if both email and phone are unusable."""

    email = applicant.get("email")
    phone = applicant.get("phone")
    email_text = email.strip() if isinstance(email, str) else ""
    phone_text = phone.strip() if isinstance(phone, str) else ""
    if email_text or phone_text:
        return None
    return "missing_contact: applicant.email and applicant.phone are blank or missing"


def _extract_areas(raw: dict[str, Any]) -> tuple[list[str] | None, str | None]:
    """Return normalised, de-duplicated requested area ids, or a reason."""

    value = raw.get("requested_areas")
    if value is None:
        return None, "missing_requested_areas: requested_areas is missing"

    if isinstance(value, str):
        items: list[Any] = [value]
    elif isinstance(value, list):
        items = value
    else:
        return None, (
            "bad_field_type: requested_areas must be a list or string, "
            f"got {_type_name(value)}"
        )

    areas: list[str] = []
    for item in items:
        if isinstance(item, str) and item.strip():
            normalised = item.strip().lower()
            if normalised not in areas:
                areas.append(normalised)

    if not areas:
        return None, (
            "missing_requested_areas: requested_areas has no usable area ids"
        )
    return areas, None


def _normalise_application(
    raw: dict[str, Any],
    application_id: str,
    areas: list[str],
    warnings: list[str],
) -> dict[str, Any]:
    """Trim display fields, normalise area ids, and keep raw evidence text.

    experience and project_idea are copied exactly as parsed.  Evidence quotes
    must be exact substrings of these raw fields, so trimming them here would
    make valid quotes fail later.
    """

    data = dict(raw)
    data["application_id"] = application_id
    data["requested_areas"] = list(areas)

    applicant = raw.get("applicant")
    if isinstance(applicant, dict):
        clean_applicant = dict(applicant)
        for key in ("name", "email", "phone", "date_of_birth"):
            value = clean_applicant.get(key)
            if isinstance(value, str):
                clean_applicant[key] = value.strip()
            elif value is not None and key in clean_applicant:
                warnings.append(
                    f"applicant.{key} is not a string: {_type_name(value)}"
                )

        stated_age = clean_applicant.get("stated_age")
        if isinstance(stated_age, str) and stated_age.strip().isdigit():
            clean_applicant["stated_age"] = int(stated_age.strip())
        elif stated_age is not None and (
            isinstance(stated_age, bool) or not isinstance(stated_age, int)
        ):
            warnings.append(
                "applicant.stated_age is not an integer: "
                f"{_type_name(stated_age)}"
            )

        data["applicant"] = clean_applicant

    for key in ("experience", "project_idea"):
        value = raw.get(key)
        if isinstance(value, str):
            # Preserve exact raw text for evidence quotes.
            data[key] = value
        else:
            data[key] = ""
            warnings.append(f"{key} is missing, null or not a string")

    channel = raw.get("channel")
    if isinstance(channel, str):
        data["channel"] = channel.strip().lower()

    submitted_at = raw.get("submitted_at")
    if isinstance(submitted_at, str):
        data["submitted_at"] = submitted_at.strip()

    guardian = raw.get("guardian")
    if isinstance(guardian, dict):
        clean_guardian = dict(guardian)
        for key in ("name", "email", "phone", "relationship"):
            value = clean_guardian.get(key)
            if isinstance(value, str):
                clean_guardian[key] = value.strip()
        data["guardian"] = clean_guardian
    elif guardian is not None:
        warnings.append(
            f"guardian is not an object or null: {_type_name(guardian)}"
        )

    availability = raw.get("availability")
    if isinstance(availability, dict):
        clean_availability = dict(availability)
        for key in ("timezone", "notes"):
            value = clean_availability.get(key)
            if isinstance(value, str):
                clean_availability[key] = value.strip()

        windows = clean_availability.get("windows")
        if isinstance(windows, list):
            clean_windows = []
            for window in windows:
                if isinstance(window, dict):
                    clean_window = dict(window)
                    for key in ("day", "from", "to"):
                        value = clean_window.get(key)
                        if isinstance(value, str):
                            clean_window[key] = value.strip()
                    clean_windows.append(clean_window)
                else:
                    clean_windows.append(window)
                    warnings.append(
                        "availability.windows contains "
                        f"{_type_name(window)}"
                    )
            clean_availability["windows"] = clean_windows
        elif windows is not None:
            warnings.append(
                "availability.windows is not a list: "
                f"{_type_name(windows)}"
            )
        data["availability"] = clean_availability
    elif availability is not None:
        warnings.append(
            f"availability is not an object: {_type_name(availability)}"
        )

    inductions = raw.get("inductions")
    if isinstance(inductions, list):
        clean_inductions = []
        for item in inductions:
            if isinstance(item, dict):
                clean_item = dict(item)
                for key in ("induction", "completed_on"):
                    value = clean_item.get(key)
                    if isinstance(value, str):
                        clean_item[key] = value.strip()
                clean_inductions.append(clean_item)
            else:
                clean_inductions.append(item)
                warnings.append(f"inductions contains {_type_name(item)}")
        data["inductions"] = clean_inductions
    elif inductions is not None:
        warnings.append(
            f"inductions is not a list: {_type_name(inductions)}"
        )

    emergency_contact = raw.get("emergency_contact")
    if isinstance(emergency_contact, dict):
        clean_contact = dict(emergency_contact)
        for key in ("name", "phone", "relationship"):
            value = clean_contact.get(key)
            if isinstance(value, str):
                clean_contact[key] = value.strip()
        data["emergency_contact"] = clean_contact
    elif emergency_contact is not None:
        warnings.append(
            "emergency_contact is not an object: "
            f"{_type_name(emergency_contact)}"
        )

    return data
