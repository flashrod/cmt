"""SQLite storage for the review app.

Two kinds of table live here, and keeping them apart is the point:

- derived data (`applications`, `rule_checks`, `drafts`) is replaced on every
  import, because it comes from the pipeline;
- staff decisions (`decisions`, `decision_history`) are never replaced by an
  import, and history rows are only ever inserted.

Decisions live in their own tables so a re-run of the pipeline cannot touch
them by accident.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

DECISIONS = ("book_induction", "ask_more_info", "decline")

SCHEMA = """
CREATE TABLE IF NOT EXISTS applications (
    application_id TEXT PRIMARY KEY,
    json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS rule_checks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    application_id TEXT NOT NULL,
    area_id TEXT NOT NULL,
    check_name TEXT NOT NULL,
    result TEXT NOT NULL,
    detail TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS rule_checks_application
    ON rule_checks (application_id);

CREATE TABLE IF NOT EXISTS drafts (
    application_id TEXT PRIMARY KEY,
    json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS decisions (
    application_id TEXT PRIMARY KEY,
    decision TEXT NOT NULL CHECK (
        decision IN ('book_induction', 'ask_more_info', 'decline')
    ),
    reason TEXT,
    note TEXT,
    decided_by TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS decision_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    application_id TEXT NOT NULL,
    decision TEXT NOT NULL,
    reason TEXT,
    note TEXT,
    decided_by TEXT NOT NULL,
    changed_at TEXT NOT NULL,
    previous_decision TEXT,
    version INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS decision_history_application
    ON decision_history (application_id, id);
"""


class VersionConflict(Exception):
    """Raised when a decision save carries an out-of-date version."""

    def __init__(self, current_version: int) -> None:
        super().__init__(f"decision is at version {current_version}")
        self.current_version = current_version


class UnknownApplication(Exception):
    """Raised when a decision names an application that was never imported."""


def connect(path: str | Path) -> sqlite3.Connection:
    """Open the database in autocommit mode so transactions are explicit."""

    connection = sqlite3.connect(str(path))
    connection.row_factory = sqlite3.Row
    connection.isolation_level = None
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def init_db(connection: sqlite3.Connection) -> None:
    """Create every table and index if it is not there yet."""

    connection.executescript(SCHEMA)


def now_utc() -> str:
    """Return the current UTC time as an ISO 8601 string with offset."""

    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def get_decision(
    connection: sqlite3.Connection, application_id: str
) -> dict[str, object] | None:
    """Return the current decision row for an application, if there is one."""

    row = connection.execute(
        "SELECT * FROM decisions WHERE application_id = ?",
        (application_id,),
    ).fetchone()
    return dict(row) if row is not None else None


def get_history(
    connection: sqlite3.Connection, application_id: str
) -> list[dict[str, object]]:
    """Return the decision history, oldest first."""

    rows = connection.execute(
        "SELECT * FROM decision_history WHERE application_id = ? "
        "ORDER BY id",
        (application_id,),
    ).fetchall()
    return [dict(row) for row in rows]


def save_decision(
    connection: sqlite3.Connection,
    application_id: str,
    decision: str,
    reason: str,
    note: str,
    decided_by: str,
    expected_version: int,
) -> dict[str, object]:
    """Replace a decision and append history in one transaction.

    `expected_version` is what the reviewer saw. Zero means "no decision yet".
    A mismatch raises `VersionConflict` and changes nothing, so two reviewers
    cannot silently overwrite each other.
    """

    connection.execute("BEGIN IMMEDIATE")
    try:
        exists = connection.execute(
            "SELECT 1 FROM applications WHERE application_id = ?",
            (application_id,),
        ).fetchone()
        if exists is None:
            raise UnknownApplication(application_id)

        current = get_decision(connection, application_id)
        current_version = int(current["version"]) if current else 0
        if expected_version != current_version:
            raise VersionConflict(current_version)

        new_version = current_version + 1
        previous_decision = str(current["decision"]) if current else None
        changed_at = now_utc()

        connection.execute(
            """
            INSERT INTO decisions (
                application_id, decision, reason, note, decided_by,
                updated_at, version
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (application_id) DO UPDATE SET
                decision = excluded.decision,
                reason = excluded.reason,
                note = excluded.note,
                decided_by = excluded.decided_by,
                updated_at = excluded.updated_at,
                version = excluded.version
            """,
            (
                application_id,
                decision,
                reason,
                note,
                decided_by,
                changed_at,
                new_version,
            ),
        )
        connection.execute(
            """
            INSERT INTO decision_history (
                application_id, decision, reason, note, decided_by,
                changed_at, previous_decision, version
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                application_id,
                decision,
                reason,
                note,
                decided_by,
                changed_at,
                previous_decision,
                new_version,
            ),
        )
        connection.commit()
    except Exception:
        connection.rollback()
        raise

    return {
        "application_id": application_id,
        "decision": decision,
        "reason": reason,
        "note": note,
        "decided_by": decided_by,
        "updated_at": changed_at,
        "version": new_version,
        "previous_decision": previous_decision,
    }
