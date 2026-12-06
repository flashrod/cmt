"""Tests for the review backend: importer, JSON API and decision handling."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from app import db
from app.server import create_app


def write_outputs(
    tmp_path: Path,
    applications: list[dict],
    drafts: list[dict] | None = None,
    checks: list[dict] | None = None,
    write_areas: bool = True,
) -> Path:
    """Write pipeline-style output files and return the output dir."""

    output_dir = tmp_path / "output"
    output_dir.mkdir(parents=True)
    with (output_dir / "applications_current.jsonl").open(
        "w", encoding="utf-8"
    ) as fh:
        for application in applications:
            fh.write(json.dumps(application) + "\n")
    if drafts is None:
        drafts = []
    with (output_dir / "drafts.jsonl").open("w", encoding="utf-8") as fh:
        for draft in drafts:
            fh.write(json.dumps(draft) + "\n")
    if checks is None:
        checks = []
    with (output_dir / "rule_checks.csv").open(
        "w", encoding="utf-8", newline=""
    ) as fh:
        writer = csv.DictWriter(
            fh,
            fieldnames=(
                "application_id",
                "area_id",
                "check",
                "result",
                "detail",
            ),
        )
        writer.writeheader()
        for check in checks:
            writer.writerow(check)
    return output_dir


def make_application(application_id: str = "APP-1") -> dict:
    """Return a minimal current application record."""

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
        "requested_areas": ["wood"],
        "availability": {
            "timezone": "Asia/Kolkata",
            "windows": [{"day": "Tue", "from": "18:00", "to": "20:00"}],
            "notes": "",
        },
        "experience": "I know joinery.",
        "project_idea": "A bookshelf.",
        "inductions": [],
        "emergency_contact": {"name": "", "phone": "", "relationship": ""},
    }


def make_draft(application_id: str = "APP-1") -> dict:
    """Return a minimal draft record."""

    return {
        "application_id": application_id,
        "tags": ["woodworking"],
        "summary": "Wants the woodshop.",
        "suggested_areas": [],
        "evidence": [],
        "questions_for_staff": [],
        "needs_review": False,
        "review_reasons": [],
        "drafted_by": "offline",
        "model": "",
    }


def make_check(
    application_id: str = "APP-1",
    area_id: str = "wood",
    check: str = "area_open",
    result: str = "pass",
    detail: str = "status open",
) -> dict:
    """Return one rule-check row."""

    return {
        "application_id": application_id,
        "area_id": area_id,
        "check": check,
        "result": result,
        "detail": detail,
    }


def app_client(tmp_path: Path) -> pytest.FixtureRequest:
    """Build a test client backed by fresh input/output/db files."""

    input_dir = tmp_path / "input"
    input_dir.mkdir(parents=True)
    output_dir = tmp_path / "output"
    output_dir.mkdir(parents=True)
    db_path = tmp_path / "decisions.db"

    app = create_app(input_dir, output_dir, db_path)
    app.testing = True
    return app.test_client()


def test_import_replaces_derived_data_but_not_decisions(tmp_path: Path) -> None:
    input_dir = tmp_path / "input"
    input_dir.mkdir(parents=True)
    (input_dir / "applications.jsonl").write_text(
        json.dumps(make_application("APP-1")) + "\n", encoding="utf-8"
    )
    output_dir = tmp_path / "output"
    write_outputs(tmp_path, [make_application("APP-1")], [make_draft()], [make_check()])
    app = create_app(input_dir, output_dir, tmp_path / "decisions.db")
    client = app.test_client()

    client.put(
        "/api/applications/APP-1/decision",
        json={
            "decision": "book_induction",
            "reason": "",
            "note": "needs the woodshop induction",
            "decided_by": "Sam",
            "version": 0,
        },
    )

    # Re-import with the same database: derived tables are replaced, decisions stay.
    from app.importer import import_outputs

    connection = db.connect(tmp_path / "decisions.db")
    try:
        import_outputs(connection, output_dir)
    finally:
        connection.close()

    detail = client.get("/api/applications/APP-1").get_json()
    assert detail["decision"] is not None
    assert detail["decision"]["decision"] == "book_induction"
    assert len(detail["history"]) == 1
    assert detail["rule_checks"][0]["area_id"] == "wood"


def test_meta_returns_counts_and_export_date(tmp_path: Path) -> None:
    input_dir = tmp_path / "input"
    input_dir.mkdir(parents=True)
    output_dir = write_outputs(
        tmp_path, [make_application("APP-1"), make_application("APP-2")]
    )
    client = create_app(input_dir, output_dir, tmp_path / "db").test_client()

    meta = client.get("/api/meta").get_json()
    assert meta["counts"]["applications"] == 2
    assert meta["counts"]["drafts"] == 0
    assert meta["counts"]["decisions"] == 0
    assert meta["export_date"] == "2026-12-01"
    assert meta["import"]["applications"] == 2


def test_meta_import_warnings_for_missing_outputs(tmp_path: Path) -> None:
    input_dir = tmp_path / "input"
    input_dir.mkdir(parents=True)
    (input_dir / "applications.jsonl").write_text(
        json.dumps(make_application()) + "\n", encoding="utf-8"
    )
    (input_dir / "areas.json").write_text("{}", encoding="utf-8")
    output_dir = tmp_path / "output"
    output_dir.mkdir()
    # No output files at all.

    client = create_app(input_dir, output_dir, tmp_path / "db").test_client()
    meta = client.get("/api/meta").get_json()

    assert meta["import"]["applications"] == 0
    assert any("not found" in warning for warning in meta["import"]["warnings"])


def test_areas_returns_areas_json(tmp_path: Path) -> None:
    input_dir = tmp_path / "input"
    input_dir.mkdir(parents=True)
    (input_dir / "areas.json").write_text(
        json.dumps({"areas": [{"area_id": "WOOD", "name": "Woodshop"}]}),
        encoding="utf-8",
    )
    output_dir = tmp_path / "output"
    output_dir.mkdir()
    client = create_app(input_dir, output_dir, tmp_path / "db").test_client()

    areas = client.get("/api/areas").get_json()
    assert areas["areas"][0]["area_id"] == "WOOD"


def test_list_applications_returns_page(tmp_path: Path) -> None:
    input_dir = tmp_path / "input"
    input_dir.mkdir(parents=True)
    applications = [make_application(f"APP-{i:03d}") for i in range(1, 6)]
    drafts = [make_draft(f"APP-{i:03d}") for i in range(1, 6)]
    output_dir = write_outputs(tmp_path, applications, drafts)
    client = create_app(input_dir, output_dir, tmp_path / "db").test_client()

    page = client.get("/api/applications?page=1").get_json()
    assert len(page["items"]) == 5
    assert page["total"] == 5
    assert page["page"] == 1
    assert page["items"][0]["application_id"] == "APP-001"


def test_list_filters_by_status_and_result(tmp_path: Path) -> None:
    input_dir = tmp_path / "input"
    input_dir.mkdir(parents=True)
    applications = [
        make_application("APP-1"),
        make_application("APP-2"),
    ]
    drafts = [
        {**make_draft("APP-1"), "needs_review": True},
        {**make_draft("APP-2"), "needs_review": False},
    ]
    checks = [
        make_check("APP-1", "wood", "area_open", "fail", "closed"),
        make_check("APP-2", "elec", "area_open", "pass", "status open"),
    ]
    output_dir = write_outputs(tmp_path, applications, drafts, checks)
    client = create_app(input_dir, output_dir, tmp_path / "db").test_client()

    has_fail = client.get("/api/applications?result=has_fail").get_json()
    assert [item["application_id"] for item in has_fail["items"]] == ["APP-1"]

    all_pass = client.get("/api/applications?result=all_pass").get_json()
    assert [item["application_id"] for item in all_pass["items"]] == ["APP-2"]

    undecided = client.get("/api/applications?status=undecided").get_json()
    assert [item["application_id"] for item in undecided["items"]] == [
        "APP-1",
        "APP-2",
    ]


def test_list_search_and_area_filter(tmp_path: Path) -> None:
    input_dir = tmp_path / "input"
    input_dir.mkdir(parents=True)
    app_a = make_application("APP-1")
    app_b = make_application("APP-2")
    app_b["applicant"]["name"] = "Ada Wong"
    app_b["requested_areas"] = ["elec"]
    applications = [app_a, app_b]
    drafts = [make_draft("APP-1"), make_draft("APP-2")]
    output_dir = write_outputs(tmp_path, applications, drafts)
    client = create_app(input_dir, output_dir, tmp_path / "db").test_client()

    found = client.get("/api/applications?q=Ada").get_json()
    assert [item["application_id"] for item in found["items"]] == ["APP-2"]

    wood = client.get("/api/applications?area=wood").get_json()
    assert [item["application_id"] for item in wood["items"]] == ["APP-1"]


def test_list_sort_options(tmp_path: Path) -> None:
    input_dir = tmp_path / "input"
    input_dir.mkdir(parents=True)
    applications = [make_application("APP-2"), make_application("APP-1")]
    drafts = [make_draft("APP-2"), make_draft("APP-1")]
    output_dir = write_outputs(tmp_path, applications, drafts)
    client = create_app(input_dir, output_dir, tmp_path / "db").test_client()

    by_id = client.get("/api/applications?sort=id").get_json()
    assert [item["application_id"] for item in by_id["items"]] == [
        "APP-1",
        "APP-2",
    ]

    by_submitted_desc = client.get(
        "/api/applications?sort=submitted_desc"
    ).get_json()
    assert [item["application_id"] for item in by_submitted_desc["items"]] == [
        "APP-2",
        "APP-1",
    ]


def test_get_application_detail(tmp_path: Path) -> None:
    input_dir = tmp_path / "input"
    input_dir.mkdir(parents=True)
    applications = [make_application()]
    drafts = [make_draft()]
    checks = [make_check(), make_check(area_id="elec", check="age", result="unclear", detail="DOB missing")]
    output_dir = write_outputs(tmp_path, applications, drafts, checks)
    client = create_app(input_dir, output_dir, tmp_path / "db").test_client()

    detail = client.get("/api/applications/APP-1").get_json()
    assert detail["application"]["application_id"] == "APP-1"
    assert {row["area_id"] for row in detail["rule_checks"]} == {"wood", "elec"}
    results = {row["area_id"]: row["result"] for row in detail["rule_checks"]}
    assert results["elec"] == "unclear"
    assert results["wood"] == "pass"
    assert detail["draft"]["tags"] == ["woodworking"]
    assert detail["decision"] is None
    assert detail["history"] == []


def test_get_unknown_application_is_404(tmp_path: Path) -> None:
    input_dir = tmp_path / "input"
    input_dir.mkdir(parents=True)
    output_dir = write_outputs(tmp_path, [])
    client = create_app(input_dir, output_dir, tmp_path / "db").test_client()

    response = client.get("/api/applications/NOPE")
    assert response.status_code == 404
    assert response.get_json()["error"] == "unknown application"


def test_save_decision_requires_reason_for_decline(tmp_path: Path) -> None:
    input_dir = tmp_path / "input"
    input_dir.mkdir(parents=True)
    output_dir = write_outputs(tmp_path, [make_application()])
    client = create_app(input_dir, output_dir, tmp_path / "db").test_client()

    response = client.put(
        "/api/applications/APP-1/decision",
        json={
            "decision": "decline",
            "reason": "",
            "note": "",
            "decided_by": "Sam",
            "version": 0,
        },
    )
    assert response.status_code == 400
    assert "reason" in response.get_json()["error"].lower()


def test_save_decision_records_history(tmp_path: Path) -> None:
    input_dir = tmp_path / "input"
    input_dir.mkdir(parents=True)
    output_dir = write_outputs(tmp_path, [make_application()])
    client = create_app(input_dir, output_dir, tmp_path / "db").test_client()

    first = client.put(
        "/api/applications/APP-1/decision",
        json={
            "decision": "book_induction",
            "reason": "",
            "note": "book the woodshop induction",
            "decided_by": "Sam",
            "version": 0,
        },
    ).get_json()["decision"]
    assert first["version"] == 1
    assert first["previous_decision"] is None

    detail = client.get("/api/applications/APP-1").get_json()
    assert detail["decision"]["version"] == 1
    assert len(detail["history"]) == 1
    assert detail["history"][0]["previous_decision"] is None

    # Change it: version must match, history grows.
    second = client.put(
        "/api/applications/APP-1/decision",
        json={
            "decision": "ask_more_info",
            "reason": "need availability notes",
            "note": "call the applicant",
            "decided_by": "Sam",
            "version": 1,
        },
    ).get_json()["decision"]
    assert second["version"] == 2
    assert second["previous_decision"] == "book_induction"

    detail = client.get("/api/applications/APP-1").get_json()
    assert detail["decision"]["decision"] == "ask_more_info"
    assert len(detail["history"]) == 2


def test_save_decision_conflict_is_409(tmp_path: Path) -> None:
    input_dir = tmp_path / "input"
    input_dir.mkdir(parents=True)
    output_dir = write_outputs(tmp_path, [make_application()])
    client = create_app(input_dir, output_dir, tmp_path / "db").test_client()

    client.put(
        "/api/applications/APP-1/decision",
        json={
            "decision": "book_induction",
            "reason": "",
            "note": "x",
            "decided_by": "Sam",
            "version": 0,
        },
    )
    response = client.put(
        "/api/applications/APP-1/decision",
        json={
            "decision": "decline",
            "reason": "no",
            "note": "",
            "decided_by": "Sam",
            "version": 0,
        },
    )
    assert response.status_code == 409
    assert response.get_json()["current_version"] == 1


def test_save_unknown_application_is_404(tmp_path: Path) -> None:
    input_dir = tmp_path / "input"
    input_dir.mkdir(parents=True)
    output_dir = write_outputs(tmp_path, [])
    client = create_app(input_dir, output_dir, tmp_path / "db").test_client()

    response = client.put(
        "/api/applications/NOPE/decision",
        json={
            "decision": "decline",
            "reason": "no",
            "note": "",
            "decided_by": "Sam",
            "version": 0,
        },
    )
    assert response.status_code == 404


def test_decisions_csv_download(tmp_path: Path) -> None:
    input_dir = tmp_path / "input"
    input_dir.mkdir(parents=True)
    output_dir = write_outputs(tmp_path, [make_application()])
    client = create_app(input_dir, output_dir, tmp_path / "db").test_client()

    client.put(
        "/api/applications/APP-1/decision",
        json={
            "decision": "decline",
            "reason": "=EVIL()",
            "note": "+CMD|'X'!A1",
            "decided_by": "Sam",
            "version": 0,
        },
    )

    response = client.get("/api/decisions.csv")
    assert response.status_code == 200
    assert response.headers["Content-Type"].startswith("text/csv")
    text = response.data.decode("utf-8")
    assert "application_id,decision,reason,note,decided_by,decided_at" in text
    assert "'=EVIL()" in text
    assert "'+CMD|'X'!A1" in text


def test_unknown_api_path_returns_json_404(tmp_path: Path) -> None:
    input_dir = tmp_path / "input"
    input_dir.mkdir(parents=True)
    output_dir = write_outputs(tmp_path, [])
    client = create_app(input_dir, output_dir, tmp_path / "db").test_client()

    response = client.get("/api/does-not-exist")
    assert response.status_code == 404
    assert response.get_json()["error"] == "not found"
