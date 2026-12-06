"""Load the pipeline outputs into SQLite for the review app.

Re-importing replaces only the derived tables. Decisions and decision history
are never read, written or deleted here, so a pipeline re-run cannot lose a
reviewer's work.
"""

from __future__ import annotations

import csv
import json
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

from app.db import init_db
from pipeline.config import (
    APPLICATIONS_CURRENT_FILENAME,
    DRAFTS_FILENAME,
    RULE_CHECKS_FILENAME,
)

REQUIRED_CHECK_COLUMNS = (
    "application_id",
    "area_id",
    "check",
    "result",
    "detail",
)


@dataclass
class ImportSummary:
    """What one import found, plus anything the UI should tell the user."""

    applications: int = 0
    rule_checks: int = 0
    drafts: int = 0
    warnings: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, object]:
        """Return a JSON-friendly copy for /api/meta."""

        return {
            "applications": self.applications,
            "rule_checks": self.rule_checks,
            "drafts": self.drafts,
            "warnings": list(self.warnings),
        }


def import_outputs(
    connection: sqlite3.Connection, output_dir: Path
) -> ImportSummary:
    """Replace applications, rule checks and drafts; leave decisions alone."""

    init_db(connection)
    summary = ImportSummary()

    applications = _read_jsonl(
        output_dir / APPLICATIONS_CURRENT_FILENAME, "applications", summary
    )
    drafts = _read_jsonl(output_dir / DRAFTS_FILENAME, "drafts", summary)
    checks = _read_rule_checks(
        output_dir / RULE_CHECKS_FILENAME, summary
    )

    application_ids = {
        row["application_id"] for row in applications
    }
    kept_drafts = [
        row for row in drafts if row["application_id"] in application_ids
    ]
    if len(kept_drafts) != len(drafts):
        summary.warnings.append(
            f"{len(drafts) - len(kept_drafts)} draft(s) had no matching "
            "application and were skipped"
        )

    connection.execute("BEGIN")
    try:
        connection.execute("DELETE FROM applications")
        connection.execute("DELETE FROM rule_checks")
        connection.execute("DELETE FROM drafts")

        connection.executemany(
            "INSERT INTO applications (application_id, json) VALUES (?, ?)",
            [(row["application_id"], row["json"]) for row in applications],
        )
        connection.executemany(
            """
            INSERT INTO rule_checks (
                application_id, area_id, check_name, result, detail
            ) VALUES (?, ?, ?, ?, ?)
            """,
            [
                (
                    row["application_id"],
                    row["area_id"],
                    row["check_name"],
                    row["result"],
                    row["detail"],
                )
                for row in checks
            ],
        )
        connection.executemany(
            "INSERT INTO drafts (application_id, json) VALUES (?, ?)",
            [(row["application_id"], row["json"]) for row in kept_drafts],
        )
        connection.commit()
    except Exception:
        connection.rollback()
        raise

    summary.applications = len(applications)
    summary.rule_checks = len(checks)
    summary.drafts = len(kept_drafts)
    return summary


def _read_jsonl(
    path: Path, label: str, summary: ImportSummary
) -> list[dict[str, str]]:
    """Read a JSON Lines file, skipping lines that are not usable objects."""

    if not path.exists():
        summary.warnings.append(f"{path.name} not found; {label} will be empty")
        return []

    rows: list[dict[str, str]] = []
    skipped = 0
    with path.open("r", encoding="utf-8-sig", errors="replace") as handle:
        for line in handle:
            if not line.strip():
                continue
            try:
                data = json.loads(line)
            except json.JSONDecodeError:
                skipped += 1
                continue
            if not isinstance(data, dict):
                skipped += 1
                continue
            application_id = data.get("application_id")
            if not isinstance(application_id, str) or not application_id:
                skipped += 1
                continue
            rows.append(
                {
                    "application_id": application_id,
                    "json": json.dumps(data, ensure_ascii=False),
                }
            )

    if skipped:
        summary.warnings.append(
            f"{skipped} line(s) in {path.name} were not usable and were skipped"
        )
    return rows


def _read_rule_checks(
    path: Path, summary: ImportSummary
) -> list[dict[str, str]]:
    """Read rule_checks.csv, skipping rows without the required columns."""

    if not path.exists():
        summary.warnings.append(
            f"{path.name} not found; rule checks will be empty"
        )
        return []

    rows: list[dict[str, str]] = []
    skipped = 0
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None or any(
            column not in reader.fieldnames
            for column in REQUIRED_CHECK_COLUMNS
        ):
            summary.warnings.append(
                f"{path.name} does not have the expected columns and was "
                "ignored"
            )
            return []

        for row in reader:
            if any(
                not str(row.get(column, "")).strip()
                for column in REQUIRED_CHECK_COLUMNS
            ):
                skipped += 1
                continue
            rows.append(
                {
                    "application_id": row["application_id"],
                    "area_id": row["area_id"],
                    "check_name": row["check"],
                    "result": row["result"],
                    "detail": row["detail"],
                }
            )

    if skipped:
        summary.warnings.append(
            f"{skipped} row(s) in {path.name} had blank values and were skipped"
        )
    return rows
