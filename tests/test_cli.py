"""Tests for the pipeline command-line entry point."""

from __future__ import annotations

import csv
import json
from pathlib import Path

from pipeline.__main__ import main


def make_application(application_id: str = "APP-1") -> dict[str, object]:
    """Return a minimal valid application for CLI tests."""

    return {
        "application_id": application_id,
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


def read_rejected(path: Path) -> list[dict[str, str]]:
    """Read rejected.csv from an output folder."""

    with path.open("r", encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def test_cli_writes_rejected_csv(tmp_path: Path) -> None:
    input_dir = tmp_path / "input"
    output_dir = tmp_path / "output"
    input_dir.mkdir()
    (input_dir / "applications.jsonl").write_text(
        json.dumps(make_application()) + "\n"
        + '{"application_id": "APP-2", "applicant": {' + "\n",
        encoding="utf-8",
    )

    exit_code = main(
        [
            "--input",
            str(input_dir),
            "--output",
            str(output_dir),
            "--offline",
        ]
    )

    assert exit_code == 0
    rows = read_rejected(output_dir / "rejected.csv")
    assert len(rows) == 1
    assert rows[0]["line_number"] == "2"
    assert rows[0]["reason"].startswith("invalid_json")


def test_cli_accepts_as_of(tmp_path: Path) -> None:
    input_dir = tmp_path / "input"
    output_dir = tmp_path / "output"
    input_dir.mkdir()
    (input_dir / "applications.jsonl").write_text(
        json.dumps(make_application()) + "\n",
        encoding="utf-8",
    )

    exit_code = main(
        [
            "--input",
            str(input_dir),
            "--output",
            str(output_dir),
            "--offline",
            "--as-of",
            "2027-01-01",
        ]
    )

    assert exit_code == 0
    assert (output_dir / "rejected.csv").exists()


def test_missing_applications_file_writes_header_only(
    tmp_path: Path,
) -> None:
    input_dir = tmp_path / "input"
    output_dir = tmp_path / "output"
    input_dir.mkdir()

    exit_code = main(
        ["--input", str(input_dir), "--output", str(output_dir)]
    )

    assert exit_code == 0
    rows = read_rejected(output_dir / "rejected.csv")
    assert rows == []


def test_missing_input_folder_returns_error(tmp_path: Path) -> None:
    exit_code = main(
        [
            "--input",
            str(tmp_path / "does-not-exist"),
            "--output",
            str(tmp_path / "output"),
        ]
    )

    assert exit_code == 2
