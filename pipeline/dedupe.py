"""Group repeat applications by person and keep the latest submission.

The identity key is name plus date of birth first, so siblings who share a
guardian's email or phone are not merged. Email, phone and finally the
application id are fallbacks for records that lack a usable name or date of
birth. Recency is compared in UTC; a record whose submitted_at cannot be read
never beats a record whose timestamp can.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from pipeline.loader import Application
from pipeline.timeutil import parse_date, parse_iso_datetime_utc

# Invisible characters seen in the data: zero-width space, zero-width
# non-joiner/joiner and a stray byte-order mark.
_INVISIBLE = dict.fromkeys(map(ord, "\u200b\u200c\u200d\ufeff"), None)

_NON_DIGITS = re.compile(r"\D")


@dataclass(frozen=True)
class Superseded:
    """One earlier submission replaced by a later one."""

    application_id: str
    replaced_by: str
    line_number: int


def dedupe_applications(
    applications: list[Application],
) -> tuple[list[Application], list[Superseded]]:
    """Return the current applications and the superseded rows.

    The winner of each identity group is the greatest UTC `submitted_at`. Ties
    are broken by the later physical line, which is the order staff entered
    them. Records with an unusable timestamp are kept but can never win over a
    record with a usable one; if every record in a group is unusable, the later
    line wins so the result is still deterministic.
    """

    groups: dict[tuple[str, ...], list[Application]] = {}
    for application in applications:
        key = identity_key(application.data)
        groups.setdefault(key, []).append(application)

    current: list[Application] = []
    superseded: list[Superseded] = []

    for group in groups.values():
        ranked = [(_recency_rank(app), app) for app in group]
        winner = max(ranked, key=lambda pair: pair[0])[1]
        current.append(winner)

        for application in group:
            if application is winner:
                continue
            superseded.append(
                Superseded(
                    application_id=application.application_id,
                    replaced_by=winner.application_id,
                    line_number=application.line_number,
                )
            )

    current.sort(key=lambda app: app.application_id)
    superseded.sort(key=lambda row: row.application_id)
    return current, superseded


def identity_key(data: dict[str, Any]) -> tuple[str, ...]:
    """Return a stable key for one person, in priority order.

    Name plus date of birth is the strongest available signal. The fallbacks
    exist for incomplete records, not to combine several signals: mixing them
    would merge two people who happen to share one field.
    """

    applicant = data.get("applicant")
    if not isinstance(applicant, dict):
        applicant = {}

    name = normalise_name(applicant.get("name"))
    date_of_birth = normalise_date_of_birth(applicant.get("date_of_birth"))
    if name and date_of_birth:
        return ("name+dob", name, date_of_birth)

    email = normalise_email(applicant.get("email"))
    if email:
        return ("email", email)

    phone = normalise_phone(applicant.get("phone"))
    if phone:
        return ("phone", phone)

    return ("application_id", str(data.get("application_id", "")))


def normalise_name(value: object) -> str:
    """Lowercase, squash whitespace and remove invisible characters."""

    if not isinstance(value, str):
        return ""
    text = unicodedata.normalize("NFKC", value).translate(_INVISIBLE)
    return " ".join(text.split()).casefold()


def normalise_email(value: object) -> str:
    """Lowercase and trim an email, removing invisible characters."""

    if not isinstance(value, str):
        return ""
    text = unicodedata.normalize("NFKC", value).translate(_INVISIBLE)
    return text.strip().casefold()


def normalise_phone(value: object) -> str:
    """Reduce a phone number to comparable digits.

    Strips punctuation, a leading `00`, an Indian `91` country code for
    12-digit values, and a single leading zero. Fewer than seven digits is not
    treated as an identifier.
    """

    if not isinstance(value, str):
        return ""
    digits = _NON_DIGITS.sub("", value)

    if digits.startswith("00"):
        digits = digits[2:]
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]

    return digits if len(digits) >= 7 else ""


def normalise_date_of_birth(value: object) -> str:
    """Return an ISO date when possible, otherwise a cleaned raw string."""

    parsed = parse_date(value)
    if parsed is not None:
        return parsed.isoformat()
    if isinstance(value, str):
        return value.strip().casefold()
    return ""


def _recency_rank(application: Application) -> tuple[int, datetime, int]:
    """Rank a submission; usable timestamps always outrank unusable ones."""

    parsed = parse_iso_datetime_utc(application.data.get("submitted_at"))
    if parsed is None:
        _add_warning(
            application,
            "submitted_at is missing or unparseable; "
            "cannot be ranked by recency",
        )
        return (0, datetime.min.replace(tzinfo=timezone.utc), application.line_number)
    return (1, parsed, application.line_number)


def _add_warning(application: Application, message: str) -> None:
    """Add a warning once, so ranking the same record twice is harmless."""

    if message not in application.warnings:
        application.warnings.append(message)
