"""Tests for line-by-line validation and normalisation."""

from __future__ import annotations

import json
from pathlib import Path

from pipeline.loader import load_applications


def make_application(**overrides: object) -> dict[str, object]:
    """Return a small valid application, with selected fields overridden."""

    application: dict[str, object] = {
        "application_id": "APP-1",
        "submitted_at": "2026-11-01T10:00:00+05:30",
        "channel": "web",
        "applicant": {
            "name": "Test Person",
            "email": "test@example.com",
            "phone": "",
            "date_of_birth": "2000-01-01",
        },
        "guardian": None,
        "requested_areas": ["ELEC"],
        "availability": {
            "timezone": "Asia/Kolkata",
            "windows": [{"day": "Mon", "from": "17:00", "to": "18:00"}],
            "notes": "",
        },
        "experience": "I solder.",
        "project_idea": "A lamp.",
        "inductions": [],
        "emergency_contact": {"name": "", "phone": "", "relationship": ""},
    }
    application.update(overrides)
    return application


def write_json_lines(path: Path, values: list[object]) -> Path:
    """Write JSON objects (or raw strings) as one physical line each."""

    lines: list[str] = []
    for value in values:
        if isinstance(value, str):
            lines.append(value)
        else:
            lines.append(json.dumps(value, ensure_ascii=False))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def test_valid_application_loads_and_preserves_raw_text(tmp_path: Path) -> None:
    raw_experience = "  I solder, and I build things.\nSecond line stays.  "
    application = make_application(
        experience=raw_experience,
        project_idea="A lamp, with a comma.",
    )
    path = write_json_lines(tmp_path / "applications.jsonl", [application])

    applications, rejected = load_applications(path)

    assert rejected == []
    assert len(applications) == 1
    loaded = applications[0]
    assert loaded.line_number == 1
    assert loaded.application_id == "APP-1"
    assert loaded.data["experience"] == raw_experience
    assert loaded.data["project_idea"] == "A lamp, with a comma."
    assert loaded.data["requested_areas"] == ["elec"]


def test_malformed_json_is_rejected_with_line_number(tmp_path: Path) -> None:
    path = write_json_lines(
        tmp_path / "applications.jsonl",
        [
            make_application(),
            '{"application_id": "APP-2", "applicant": {',
        ],
    )

    applications, rejected = load_applications(path)

    assert len(applications) == 1
    assert len(rejected) == 1
    assert rejected[0].line_number == 2
    assert rejected[0].application_id == ""
    assert rejected[0].reason.startswith("invalid_json")


def test_non_object_line_is_rejected(tmp_path: Path) -> None:
    path = write_json_lines(
        tmp_path / "applications.jsonl",
        [json.dumps(["not", "an", "object"])],
    )

    applications, rejected = load_applications(path)

    assert applications == []
    assert len(rejected) == 1
    assert rejected[0].reason.startswith("not_an_object")


def test_missing_or_blank_application_id_is_rejected(tmp_path: Path) -> None:
    missing = make_application()
    missing.pop("application_id")
    blank = make_application(application_id="   ")
    null_id = make_application(application_id=None)

    path = write_json_lines(
        tmp_path / "applications.jsonl", [missing, blank, null_id]
    )
    applications, rejected = load_applications(path)

    assert applications == []
    assert [row.line_number for row in rejected] == [1, 2, 3]
    assert all(
        row.reason.startswith("missing_application_id") for row in rejected
    )


def test_blank_name_is_rejected(tmp_path: Path) -> None:
    missing = make_application(
        applicant={"email": "a@example.com", "phone": ""}
    )
    blank = make_application(
        applicant={
            "name": "   ",
            "email": "a@example.com",
            "phone": "",
            "date_of_birth": "2000-01-01",
        }
    )
    wrong_type = make_application(
        applicant={
            "name": 42,
            "email": "a@example.com",
            "phone": "",
            "date_of_birth": "2000-01-01",
        }
    )

    path = write_json_lines(
        tmp_path / "applications.jsonl", [missing, blank, wrong_type]
    )
    applications, rejected = load_applications(path)

    assert applications == []
    assert rejected[0].reason.startswith("missing_name")
    assert rejected[1].reason.startswith("missing_name")
    assert rejected[2].reason.startswith("bad_field_type")


def test_missing_contact_is_rejected(tmp_path: Path) -> None:
    both_blank = make_application(
        applicant={
            "name": "Test Person",
            "email": "   ",
            "phone": "   ",
            "date_of_birth": "2000-01-01",
        }
    )
    missing = make_application(
        applicant={
            "name": "Test Person",
            "date_of_birth": "2000-01-01",
        }
    )
    wrong_types = make_application(
        applicant={
            "name": "Test Person",
            "email": 123,
            "phone": None,
            "date_of_birth": "2000-01-01",
        }
    )

    path = write_json_lines(
        tmp_path / "applications.jsonl", [both_blank, missing, wrong_types]
    )
    applications, rejected = load_applications(path)

    assert applications == []
    assert all(row.reason.startswith("missing_contact") for row in rejected)


def test_one_contact_is_enough(tmp_path: Path) -> None:
    application = make_application(
        applicant={
            "name": "Test Person",
            "email": "   ",
            "phone": "70000 00000",
            "date_of_birth": "2000-01-01",
        }
    )
    path = write_json_lines(tmp_path / "applications.jsonl", [application])

    applications, rejected = load_applications(path)

    assert rejected == []
    assert len(applications) == 1


def test_missing_requested_areas_is_rejected(tmp_path: Path) -> None:
    missing = make_application()
    missing.pop("requested_areas")
    empty = make_application(requested_areas=[])
    blanks = make_application(requested_areas=["", "   ", None, 3])
    blank_string = make_application(requested_areas="   ")
    wrong_type = make_application(requested_areas={"area": "ELEC"})

    path = write_json_lines(
        tmp_path / "applications.jsonl",
        [missing, empty, blanks, blank_string, wrong_type],
    )
    applications, rejected = load_applications(path)

    assert applications == []
    assert all(
        row.reason.startswith("missing_requested_areas")
        for row in rejected[:4]
    )
    assert rejected[4].reason.startswith("bad_field_type")


def test_requested_areas_string_is_one_area(tmp_path: Path) -> None:
    application = make_application(requested_areas="  ELEC  ")
    path = write_json_lines(tmp_path / "applications.jsonl", [application])

    applications, rejected = load_applications(path)

    assert rejected == []
    assert applications[0].data["requested_areas"] == ["elec"]


def test_duplicate_requested_areas_are_collapsed(tmp_path: Path) -> None:
    application = make_application(
        requested_areas=["ELEC", "elec", "  ELEC  ", "WOOD", "  "]
    )
    path = write_json_lines(tmp_path / "applications.jsonl", [application])

    applications, _ = load_applications(path)

    assert applications[0].data["requested_areas"] == ["elec", "wood"]


def test_applicant_wrong_type_is_rejected(tmp_path: Path) -> None:
    application = make_application(applicant=None)
    path = write_json_lines(tmp_path / "applications.jsonl", [application])

    applications, rejected = load_applications(path)

    assert applications == []
    assert rejected[0].reason.startswith("bad_field_type")


def test_duplicate_application_id_keeps_first(tmp_path: Path) -> None:
    first = make_application(
        application_id="APP-1",
        experience="First submission.",
    )
    second = make_application(
        application_id="APP-1",
        experience="Second submission.",
    )
    path = write_json_lines(
        tmp_path / "applications.jsonl", [first, second]
    )

    applications, rejected = load_applications(path)

    assert len(applications) == 1
    assert applications[0].line_number == 1
    assert applications[0].data["experience"] == "First submission."
    assert len(rejected) == 1
    assert rejected[0].line_number == 2
    assert rejected[0].application_id == "APP-1"
    assert rejected[0].reason == (
        "duplicate_application_id: first seen on line 1"
    )


def test_invalid_line_does_not_reserve_an_id(tmp_path: Path) -> None:
    path = write_json_lines(
        tmp_path / "applications.jsonl",
        [
            '{"application_id": "APP-1", "applicant": {',
            make_application(application_id="APP-1"),
        ],
    )

    applications, rejected = load_applications(path)

    assert len(rejected) == 1
    assert rejected[0].reason.startswith("invalid_json")
    assert len(applications) == 1
    assert applications[0].application_id == "APP-1"
    assert applications[0].line_number == 2


def test_blank_line_is_rejected_and_counts_for_numbering(
    tmp_path: Path,
) -> None:
    first = make_application(application_id="APP-1")
    third = make_application(application_id="APP-3")
    path = write_json_lines(
        tmp_path / "applications.jsonl", [first, "", third]
    )

    applications, rejected = load_applications(path)

    assert len(rejected) == 1
    assert rejected[0].line_number == 2
    assert rejected[0].reason == "invalid_json: blank line"
    assert [app.line_number for app in applications] == [1, 3]


def test_bom_and_crlf_are_handled(tmp_path: Path) -> None:
    payload = json.dumps(make_application(), ensure_ascii=False)
    path = tmp_path / "applications.jsonl"
    path.write_bytes(("\ufeff" + payload + "\r\n").encode("utf-8"))

    applications, rejected = load_applications(path)

    assert rejected == []
    assert len(applications) == 1


def test_no_trailing_newline_is_handled(tmp_path: Path) -> None:
    payload = json.dumps(make_application(), ensure_ascii=False)
    path = tmp_path / "applications.jsonl"
    path.write_text(payload, encoding="utf-8")

    applications, rejected = load_applications(path)

    assert rejected == []
    assert len(applications) == 1


def test_unicode_text_is_preserved(tmp_path: Path) -> None:
    text = "मुझे इलेक्ट्रॉनिक्स पसंद है \u200b 🔨🪚"
    application = make_application(experience=text)
    path = write_json_lines(tmp_path / "applications.jsonl", [application])

    applications, _ = load_applications(path)

    assert applications[0].data["experience"] == text


def test_empty_file_loads_nothing(tmp_path: Path) -> None:
    path = tmp_path / "applications.jsonl"
    path.write_text("", encoding="utf-8")

    applications, rejected = load_applications(path)

    assert applications == []
    assert rejected == []


def test_optional_bad_types_do_not_reject(tmp_path: Path) -> None:
    application = make_application(
        experience=123,
        project_idea=None,
        guardian="not an object",
        inductions="not a list",
        availability=None,
        emergency_contact=42,
    )
    path = write_json_lines(tmp_path / "applications.jsonl", [application])

    applications, rejected = load_applications(path)

    assert rejected == []
    assert len(applications) == 1
    loaded = applications[0]
    assert loaded.data["experience"] == ""
    assert loaded.data["project_idea"] == ""
    assert loaded.warnings


def test_integer_application_id_becomes_a_string(tmp_path: Path) -> None:
    application = make_application(application_id=123)
    path = write_json_lines(tmp_path / "applications.jsonl", [application])

    applications, rejected = load_applications(path)

    assert rejected == []
    assert applications[0].application_id == "123"


def test_float_application_id_is_rejected(tmp_path: Path) -> None:
    application = make_application(application_id=1.5)
    path = write_json_lines(tmp_path / "applications.jsonl", [application])

    applications, rejected = load_applications(path)

    assert applications == []
    assert rejected[0].reason.startswith("bad_field_type")
