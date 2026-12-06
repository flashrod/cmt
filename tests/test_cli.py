"""Tests for the pipeline command-line entry point."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from pipeline import draft_llm
from pipeline.__main__ import main


def make_application(application_id: str = "APP-1") -> dict[str, object]:
    """Return a minimal valid application that passes every check."""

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
        "inductions": [
            {"induction": "IND-ELEC", "completed_on": "2026-06-01"}
        ],
        "emergency_contact": {"name": "", "phone": "", "relationship": ""},
    }


def make_areas(
    area_id: str = "ELEC",
    status: str = "open",
    slots: list[list[str]] | None = None,
) -> dict[str, object]:
    """Return an areas.json payload with one area."""

    if slots is None:
        slots = [["Mon", "17:00", "20:00"]]
    return {
        "as_of": "2026-12-01",
        "slot_timezone": "Asia/Kolkata",
        "areas": [
            {
                "area_id": area_id,
                "name": "Electronics bench",
                "min_age": 12,
                "guardian_below": 16,
                "induction": "IND-ELEC",
                "open_slots": slots,
                "capacity": 10,
                "status": status,
            }
        ],
    }


def write_input(
    input_dir: Path,
    applications: list[dict[str, object]],
    areas: dict[str, object] | None = None,
) -> None:
    """Write an input folder, optionally without areas.json."""

    input_dir.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps(app, ensure_ascii=False) for app in applications]
    (input_dir / "applications.jsonl").write_text(
        "\n".join(lines) + ("\n" if lines else ""), encoding="utf-8"
    )
    if areas is not None:
        (input_dir / "areas.json").write_text(
            json.dumps(areas, ensure_ascii=False), encoding="utf-8"
        )


def read_csv(path: Path) -> list[dict[str, str]]:
    """Read a CSV output into a list of row dictionaries."""

    with path.open("r", encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def read_jsonl(path: Path) -> list[dict[str, object]]:
    """Read a JSON Lines output into a list of objects."""

    text = path.read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def test_cli_writes_rejected_csv(tmp_path: Path) -> None:
    input_dir = tmp_path / "input"
    output_dir = tmp_path / "output"
    write_input(
        input_dir,
        [
            make_application(),
        ],
        make_areas(),
    )
    with (input_dir / "applications.jsonl").open("a", encoding="utf-8") as handle:
        handle.write('{"application_id": "APP-2", "applicant": {\n')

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
    rows = read_csv(output_dir / "rejected.csv")
    assert len(rows) == 1
    assert rows[0]["line_number"] == "2"
    assert rows[0]["reason"].startswith("invalid_json")


def test_cli_accepts_as_of(tmp_path: Path) -> None:
    input_dir = tmp_path / "input"
    output_dir = tmp_path / "output"
    write_input(input_dir, [make_application()], make_areas())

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
    # The induction completed 2026-06-01 is still valid on 2027-01-01.
    rows = read_csv(output_dir / "rule_checks.csv")
    assert any(
        row["check"] == "induction" and row["result"] == "pass"
        for row in rows
    )


def test_missing_applications_file_writes_header_only(
    tmp_path: Path,
) -> None:
    input_dir = tmp_path / "input"
    output_dir = tmp_path / "output"
    write_input(input_dir, [], make_areas())

    exit_code = main(
        ["--input", str(input_dir), "--output", str(output_dir), "--offline"]
    )

    assert exit_code == 0
    assert read_csv(output_dir / "rejected.csv") == []
    assert read_csv(output_dir / "superseded.csv") == []
    assert read_csv(output_dir / "rule_checks.csv") == []
    assert read_jsonl(output_dir / "applications_current.jsonl") == []
    assert read_jsonl(output_dir / "drafts.jsonl") == []


def test_cli_refuses_model_mode_without_env_vars(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    input_dir = tmp_path / "input"
    output_dir = tmp_path / "output"
    write_input(input_dir, [make_application()], make_areas())

    exit_code = main(["--input", str(input_dir), "--output", str(output_dir)])

    assert exit_code == 2
    assert not (output_dir / "drafts.jsonl").exists()
    assert "LLM_BASE_URL" in capsys.readouterr().err


def test_cli_model_mode_writes_llm_drafts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    input_dir = tmp_path / "input"
    output_dir = tmp_path / "output"
    write_input(input_dir, [make_application()], make_areas())

    monkeypatch.setenv("LLM_BASE_URL", "https://example.test/v1")
    monkeypatch.setenv("LLM_MODEL", "test-model")
    monkeypatch.setenv("LLM_API_KEY", "sk-not-a-real-key")

    content = json.dumps(
        {
            "tags": ["electronics"],
            "summary": "Solders small kits.",
            "suggested_areas": [{"area_id": "elec", "reason": "Mentions solder."}],
            "evidence": [{"field": "experience", "quote": "I solder."}],
            "questions_for_staff": [],
            "review_reasons": [],
            "needs_review": False,
        }
    )

    class FakeResponse:
        status_code = 200
        headers: dict[str, str] = {}

        def json(self) -> object:
            return {"choices": [{"message": {"content": content}}]}

    monkeypatch.setattr(
        draft_llm.requests, "post", lambda *args, **kwargs: FakeResponse()
    )

    exit_code = main(
        ["--input", str(input_dir), "--output", str(output_dir)]
    )

    assert exit_code == 0
    draft = read_jsonl(output_dir / "drafts.jsonl")[0]
    assert draft["drafted_by"] == "llm"
    assert draft["model"] == "test-model"
    assert "rule fail" not in " ".join(draft["review_reasons"])


def test_missing_areas_file_is_a_clear_error(tmp_path: Path) -> None:
    input_dir = tmp_path / "input"
    output_dir = tmp_path / "output"
    write_input(input_dir, [make_application()], areas=None)

    exit_code = main(
        ["--input", str(input_dir), "--output", str(output_dir), "--offline"]
    )

    assert exit_code == 2
    assert not (output_dir / "rejected.csv").exists()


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


def test_cli_supersedes_an_older_submission(tmp_path: Path) -> None:
    input_dir = tmp_path / "input"
    output_dir = tmp_path / "output"

    older = make_application("APP-1")
    older["submitted_at"] = "2026-11-01T10:00:00+05:30"
    newer = make_application("APP-2")
    newer["submitted_at"] = "2026-11-05T10:00:00+05:30"
    newer["experience"] = "The newer submission."

    write_input(input_dir, [older, newer], make_areas())

    exit_code = main(
        ["--input", str(input_dir), "--output", str(output_dir), "--offline"]
    )

    assert exit_code == 0
    assert read_csv(output_dir / "superseded.csv") == [
        {"application_id": "APP-1", "replaced_by": "APP-2"}
    ]
    current = read_jsonl(output_dir / "applications_current.jsonl")
    assert [app["application_id"] for app in current] == ["APP-2"]
    assert current[0]["experience"] == "The newer submission."
    rule_rows = read_csv(output_dir / "rule_checks.csv")
    assert {row["application_id"] for row in rule_rows} == {"APP-2"}


def test_closed_area_writes_only_the_area_open_row(tmp_path: Path) -> None:
    input_dir = tmp_path / "input"
    output_dir = tmp_path / "output"

    application = make_application()
    application["requested_areas"] = ["LASER"]
    write_input(
        input_dir,
        [application],
        make_areas(area_id="LASER", status="closed"),
    )

    exit_code = main(
        ["--input", str(input_dir), "--output", str(output_dir), "--offline"]
    )

    assert exit_code == 0
    rows = read_csv(output_dir / "rule_checks.csv")
    assert len(rows) == 1
    assert rows[0]["check"] == "area_open"
    assert rows[0]["result"] == "fail"


def test_open_area_writes_four_checks_in_order(tmp_path: Path) -> None:
    input_dir = tmp_path / "input"
    output_dir = tmp_path / "output"
    write_input(input_dir, [make_application()], make_areas())

    exit_code = main(
        ["--input", str(input_dir), "--output", str(output_dir), "--offline"]
    )

    assert exit_code == 0
    rows = read_csv(output_dir / "rule_checks.csv")
    assert [row["check"] for row in rows] == [
        "area_open",
        "age",
        "induction",
        "availability",
    ]
    assert all(row["result"] == "pass" for row in rows)


def test_unknown_area_writes_one_unclear_row(tmp_path: Path) -> None:
    input_dir = tmp_path / "input"
    output_dir = tmp_path / "output"

    application = make_application()
    application["requested_areas"] = ["ROBOTICS"]
    write_input(input_dir, [application], make_areas())

    exit_code = main(
        ["--input", str(input_dir), "--output", str(output_dir), "--offline"]
    )

    assert exit_code == 0
    rows = read_csv(output_dir / "rule_checks.csv")
    assert len(rows) == 1
    assert rows[0]["result"] == "unclear"
    assert rows[0]["detail"] == "unknown area id"


def test_cli_writes_one_draft_per_current_application(tmp_path: Path) -> None:
    input_dir = tmp_path / "input"
    output_dir = tmp_path / "output"
    write_input(input_dir, [make_application()], make_areas())

    exit_code = main(
        ["--input", str(input_dir), "--output", str(output_dir), "--offline"]
    )

    assert exit_code == 0
    drafts = read_jsonl(output_dir / "drafts.jsonl")
    assert len(drafts) == 1
    draft = drafts[0]
    assert set(draft) == {
        "application_id",
        "tags",
        "summary",
        "suggested_areas",
        "evidence",
        "questions_for_staff",
        "needs_review",
        "review_reasons",
        "drafted_by",
        "model",
    }
    assert draft["application_id"] == "APP-1"
    assert draft["drafted_by"] == "offline"
    assert draft["model"] == ""
    assert isinstance(draft["needs_review"], bool)
    for item in draft["evidence"]:
        current = read_jsonl(output_dir / "applications_current.jsonl")[0]
        assert item["quote"] in current[item["field"]]


def test_cli_draft_is_flagged_when_a_rule_fails(tmp_path: Path) -> None:
    input_dir = tmp_path / "input"
    output_dir = tmp_path / "output"

    application = make_application()
    application["inductions"] = []
    write_input(input_dir, [application], make_areas())

    exit_code = main(
        ["--input", str(input_dir), "--output", str(output_dir), "--offline"]
    )

    assert exit_code == 0
    draft = read_jsonl(output_dir / "drafts.jsonl")[0]
    assert draft["needs_review"] is True
    assert "rule fail: elec/induction" in draft["review_reasons"]
