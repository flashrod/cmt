"""Tests for the atomic CSV writer."""

from __future__ import annotations

import csv
import json
from pathlib import Path

from pipeline.writer import write_csv_atomic, write_jsonl_atomic


def read_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    """Read a CSV back into a header and a list of row dictionaries."""

    with path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        rows = list(reader)
        return list(reader.fieldnames or []), rows


def test_empty_rows_still_write_a_header(tmp_path: Path) -> None:
    path = tmp_path / "rejected.csv"

    write_csv_atomic(
        path,
        fieldnames=("line_number", "application_id", "reason"),
        rows=[],
    )

    header, rows = read_csv(path)
    assert header == ["line_number", "application_id", "reason"]
    assert rows == []


def test_commas_quotes_newlines_and_unicode_are_quoted(
    tmp_path: Path,
) -> None:
    path = tmp_path / "rejected.csv"
    reason = 'bad, "quoted", line\nsecond line — हिंदी'

    write_csv_atomic(
        path,
        fieldnames=("line_number", "application_id", "reason"),
        rows=[
            {
                "line_number": 7,
                "application_id": "APP-7",
                "reason": reason,
            }
        ],
    )

    header, rows = read_csv(path)
    assert header == ["line_number", "application_id", "reason"]
    assert rows == [
        {
            "line_number": "7",
            "application_id": "APP-7",
            "reason": reason,
        }
    ]


def test_existing_file_is_replaced_atomically(tmp_path: Path) -> None:
    path = tmp_path / "rejected.csv"
    path.write_text("old content\n", encoding="utf-8")

    write_csv_atomic(
        path,
        fieldnames=("line_number",),
        rows=[{"line_number": 1}],
    )

    header, rows = read_csv(path)
    assert header == ["line_number"]
    assert rows == [{"line_number": "1"}]
    assert list(tmp_path.glob(".rejected.csv.*.tmp")) == []


def test_parent_directories_are_created(tmp_path: Path) -> None:
    path = tmp_path / "nested" / "output" / "rejected.csv"

    write_csv_atomic(
        path,
        fieldnames=("line_number",),
        rows=[],
    )

    assert path.exists()


def test_jsonl_writer_keeps_unicode_and_nested_values(tmp_path: Path) -> None:
    path = tmp_path / "applications_current.jsonl"
    records = [
        {"application_id": "APP-1", "applicant": {"name": "ज़ोया"}},
        {"application_id": "APP-2", "experience": "line one\nline two"},
    ]

    write_jsonl_atomic(path, records)

    lines = path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    assert json.loads(lines[0])["applicant"]["name"] == "ज़ोया"
    assert json.loads(lines[1])["experience"] == "line one\nline two"


def test_jsonl_writer_replaces_the_target_and_leaves_no_temp_file(
    tmp_path: Path,
) -> None:
    path = tmp_path / "drafts.jsonl"
    path.write_text("old\n", encoding="utf-8")

    write_jsonl_atomic(path, [{"application_id": "APP-1"}])

    assert path.read_text(encoding="utf-8").strip() == '{"application_id": "APP-1"}'
    assert list(tmp_path.glob(".drafts.jsonl.*.tmp")) == []


def test_jsonl_writer_writes_an_empty_file_for_no_records(tmp_path: Path) -> None:
    path = tmp_path / "empty.jsonl"

    write_jsonl_atomic(path, [])

    assert path.exists()
    assert path.read_text(encoding="utf-8") == ""
