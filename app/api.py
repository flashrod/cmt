"""JSON API for the review app.

Every input is validated here, and every query that touches applicant text is
built with bound parameters. Rule results and drafts are read-only; the only
write path is a decision, which goes through `app.db.save_decision` so history
is appended in the same transaction.
"""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path
from typing import Any

from flask import Blueprint, Response, current_app, g, jsonify, request

from app import db
from pipeline.config import EXPORT_DATE
from pipeline.timeutil import parse_iso_datetime_utc

PAGE_SIZE = 25
MAX_QUERY_CHARS = 200
MAX_TEXT_CHARS = 2000
MAX_PAGE = 10_000

SORTS = ("submitted_desc", "submitted_asc", "id", "name")
STATUSES = ("undecided",) + db.DECISIONS
RESULTS = ("has_fail", "has_unclear", "all_pass")

bp = Blueprint("api", __name__, url_prefix="/api")


class ApiError(Exception):
    """A client mistake that should become a JSON error response."""

    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status = status


@bp.errorhandler(ApiError)
def handle_api_error(error: ApiError) -> tuple[Response, int]:
    """Turn an ApiError into `{"error": ...}` with its status code."""

    return jsonify({"error": error.message}), error.status


@bp.app_errorhandler(404)
def handle_not_found(error: Any) -> tuple[Response, int]:
    """Return JSON instead of HTML for unknown paths under /api/."""

    return jsonify({"error": "not found"}), 404


def get_db():
    """Return the request-scoped SQLite connection, opening it if needed."""

    if "db" not in g:
        g.db = db.connect(current_app.config["DB_PATH"])
    return g.db


def close_db(exception: BaseException | None = None) -> None:
    """Close the request-scoped connection at the end of the request."""

    connection = g.pop("db", None)
    if connection is not None:
        connection.close()


@bp.get("/meta")
def meta() -> Response:
    """Return counts, the output folder and any import warnings."""

    connection = get_db()
    by_decision = {name: 0 for name in db.DECISIONS}
    for row in connection.execute(
        "SELECT decision, COUNT(*) AS total FROM decisions GROUP BY decision"
    ):
        by_decision[row["decision"]] = row["total"]

    summary = current_app.config.get("IMPORT_SUMMARY")
    return jsonify(
        {
            "counts": {
                "applications": _scalar(
                    connection, "SELECT COUNT(*) FROM applications"
                ),
                "drafts": _scalar(connection, "SELECT COUNT(*) FROM drafts"),
                "decisions": _scalar(
                    connection, "SELECT COUNT(*) FROM decisions"
                ),
                "needs_review": _needs_review_count(connection),
            },
            "by_decision": by_decision,
            "output_folder": str(current_app.config["OUTPUT_DIR"]),
            "export_date": EXPORT_DATE.isoformat(),
            "import": summary.as_dict() if summary is not None else None,
        }
    )


@bp.get("/areas")
def areas() -> Response:
    """Return areas.json as it was supplied to the pipeline."""

    path = Path(current_app.config["INPUT_DIR"]) / "areas.json"
    if not path.exists():
        raise ApiError("areas.json not found in the input folder", 404)
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ApiError(f"areas.json could not be read: {exc}", 500) from exc
    return jsonify(data)


@bp.get("/applications")
def list_applications() -> Response:
    """Return one page of applications with their rule counts and decision."""

    area = _optional_text("area", 60)
    status = _optional_text("status", 30)
    result = _optional_text("result", 30)
    search = _optional_text("q", MAX_QUERY_CHARS)
    sort = request.args.get("sort") or "submitted_desc"
    needs_review = _optional_bool("needs_review")
    page = _parse_page(request.args.get("page"))

    if status is not None and status not in STATUSES:
        raise ApiError(f"status must be one of: {', '.join(STATUSES)}")
    if result is not None and result not in RESULTS:
        raise ApiError(f"result must be one of: {', '.join(RESULTS)}")
    if sort not in SORTS:
        raise ApiError(f"sort must be one of: {', '.join(SORTS)}")

    connection = get_db()
    where, params = _list_filters(area, status, result, search)
    sql = (
        "SELECT a.application_id, a.json AS application_json, "
        "drafts.json AS draft_json, "
        "d.decision, d.decided_by, d.updated_at, d.version "
        "FROM applications a "
        "LEFT JOIN drafts ON drafts.application_id = a.application_id "
        "LEFT JOIN decisions d ON d.application_id = a.application_id"
    )
    if where:
        sql += " WHERE " + " AND ".join(where)

    counts = _rule_counts(connection)
    items = [
        _list_item(row, counts.get(row["application_id"], {}))
        for row in connection.execute(sql, params)
    ]

    if needs_review is not None:
        items = [
            item for item in items if item["needs_review"] is needs_review
        ]

    items.sort(key=lambda item: _sort_key(item, sort), reverse=sort.endswith("desc"))

    total = len(items)
    start = (page - 1) * PAGE_SIZE
    return jsonify(
        {
            "items": items[start : start + PAGE_SIZE],
            "page": page,
            "page_size": PAGE_SIZE,
            "total": total,
            "pages": max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE),
            "sort": sort,
        }
    )


@bp.get("/applications/<application_id>")
def get_application(application_id: str) -> Response:
    """Return the application, rule checks, draft, decision and history."""

    connection = get_db()
    row = connection.execute(
        "SELECT json FROM applications WHERE application_id = ?",
        (application_id,),
    ).fetchone()
    if row is None:
        raise ApiError("unknown application", 404)

    checks = [
        {
            "area_id": check["area_id"],
            "check": check["check_name"],
            "result": check["result"],
            "detail": check["detail"],
        }
        for check in connection.execute(
            "SELECT area_id, check_name, result, detail FROM rule_checks "
            "WHERE application_id = ? ORDER BY area_id, id",
            (application_id,),
        )
    ]

    draft_row = connection.execute(
        "SELECT json FROM drafts WHERE application_id = ?",
        (application_id,),
    ).fetchone()

    return jsonify(
        {
            "application": json.loads(row["json"]),
            "rule_checks": checks,
            "draft": json.loads(draft_row["json"]) if draft_row else None,
            "decision": db.get_decision(connection, application_id),
            "history": db.get_history(connection, application_id),
        }
    )


@bp.put("/applications/<application_id>/decision")
def save_decision(application_id: str) -> Response:
    """Record a reviewer's decision, requiring a reason for decline."""

    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise ApiError("body must be a JSON object")

    decision = body.get("decision")
    if decision not in db.DECISIONS:
        raise ApiError(
            "decision must be one of: " + ", ".join(db.DECISIONS)
        )

    reason = _body_text(body.get("reason"), "reason")
    note = _body_text(body.get("note"), "note")
    decided_by = _body_text(body.get("decided_by"), "decided_by")

    if not decided_by:
        raise ApiError("decided_by is required")
    if decision == "decline" and not reason:
        raise ApiError("decline requires a reason")

    version = body.get("version")
    if not isinstance(version, int) or isinstance(version, bool) or version < 0:
        raise ApiError("version must be a non-negative integer")

    connection = get_db()
    try:
        saved = db.save_decision(
            connection,
            application_id,
            decision,
            reason,
            note,
            decided_by,
            version,
        )
    except db.UnknownApplication as exc:
        raise ApiError("unknown application", 404) from exc
    except db.VersionConflict as exc:
        return (
            jsonify(
                {
                    "error": "decision was changed by someone else",
                    "current_version": exc.current_version,
                }
            ),
            409,
        )

    return jsonify(
        {
            "decision": saved,
            "history": db.get_history(connection, application_id),
        }
    )


@bp.get("/decisions.csv")
def decisions_csv() -> Response:
    """Download one row per decided application, latest decision only."""

    connection = get_db()
    rows = connection.execute(
        "SELECT application_id, decision, reason, note, decided_by, "
        "updated_at FROM decisions ORDER BY application_id"
    ).fetchall()

    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(
        [
            "application_id",
            "decision",
            "reason",
            "note",
            "decided_by",
            "decided_at",
        ]
    )
    for row in rows:
        writer.writerow(
            [
                _safe_csv_cell(row["application_id"]),
                _safe_csv_cell(row["decision"]),
                _safe_csv_cell(row["reason"]),
                _safe_csv_cell(row["note"]),
                _safe_csv_cell(row["decided_by"]),
                _safe_csv_cell(row["updated_at"]),
            ]
        )

    return Response(
        buffer.getvalue(),
        mimetype="text/csv",
        headers={
            "Content-Disposition": "attachment; filename=decisions.csv"
        },
    )


def _list_filters(
    area: str | None,
    status: str | None,
    result: str | None,
    search: str | None,
) -> tuple[list[str], list[Any]]:
    """Build the WHERE clauses and parameters for the application list."""

    where: list[str] = []
    params: list[Any] = []

    if area is not None:
        where.append(
            "EXISTS (SELECT 1 FROM json_each(a.json, '$.requested_areas') "
            "WHERE value = ?)"
        )
        params.append(area)

    if status == "undecided":
        where.append("d.decision IS NULL")
    elif status is not None:
        where.append("d.decision = ?")
        params.append(status)

    if result == "has_fail":
        where.append(
            "EXISTS (SELECT 1 FROM rule_checks r "
            "WHERE r.application_id = a.application_id AND r.result = 'fail')"
        )
    elif result == "has_unclear":
        where.append(
            "EXISTS (SELECT 1 FROM rule_checks r "
            "WHERE r.application_id = a.application_id AND r.result = 'unclear')"
        )
    elif result == "all_pass":
        where.append(
            "NOT EXISTS (SELECT 1 FROM rule_checks r "
            "WHERE r.application_id = a.application_id "
            "AND r.result IN ('fail', 'unclear'))"
        )

    if search:
        needle = "%" + _escape_like(search) + "%"
        where.append(
            "(a.application_id LIKE ? ESCAPE '\\' "
            "OR json_extract(a.json, '$.applicant.name') LIKE ? ESCAPE '\\' "
            "OR json_extract(a.json, '$.experience') LIKE ? ESCAPE '\\' "
            "OR json_extract(a.json, '$.project_idea') LIKE ? ESCAPE '\\')"
        )
        params.extend([needle, needle, needle, needle])

    return where, params


def _rule_counts(connection: Any) -> dict[str, dict[str, int]]:
    """Count pass/fail/unclear rule rows per application in one query."""

    counts: dict[str, dict[str, int]] = {}
    for row in connection.execute(
        "SELECT application_id, result, COUNT(*) AS total "
        "FROM rule_checks GROUP BY application_id, result"
    ):
        counts.setdefault(row["application_id"], {})[row["result"]] = row[
            "total"
        ]
    return counts


def _list_item(row: Any, counts: dict[str, int]) -> dict[str, Any]:
    """Turn one joined row into the shape the list page needs."""

    application = _json_object(row["application_json"])
    draft = _json_object(row["draft_json"]) if "draft_json" in row.keys() else None
    applicant = application.get("applicant")
    name = applicant.get("name") if isinstance(applicant, dict) else ""
    areas = application.get("requested_areas")

    return {
        "application_id": row["application_id"],
        "applicant_name": name if isinstance(name, str) else "",
        "requested_areas": areas if isinstance(areas, list) else [],
        "channel": application.get("channel"),
        "submitted_at": application.get("submitted_at"),
        "needs_review": bool(draft.get("needs_review")) if draft else False,
        "rule_counts": {
            "pass": counts.get("pass", 0),
            "fail": counts.get("fail", 0),
            "unclear": counts.get("unclear", 0),
        },
        "decision": row["decision"],
        "decided_by": row["decided_by"],
        "decided_at": row["updated_at"],
        "version": row["version"] or 0,
    }


def _sort_key(item: dict[str, Any], sort: str) -> Any:
    """Return a comparable key for the requested sort order."""

    if sort == "id":
        return item["application_id"]
    if sort == "name":
        return item["applicant_name"].lower()

    stamp = parse_iso_datetime_utc(item["submitted_at"])
    return stamp.timestamp() if stamp is not None else float("-inf")


def _needs_review_count(connection: Any) -> int:
    """Count drafts whose needs_review flag is true."""

    total = 0
    for row in connection.execute("SELECT json FROM drafts"):
        draft = _json_object(row["json"])
        if draft.get("needs_review") is True:
            total += 1
    return total


def _scalar(connection: Any, sql: str) -> int:
    """Run a COUNT-style query and return the number."""

    row = connection.execute(sql).fetchone()
    return int(row[0]) if row is not None else 0


def _json_object(text: object) -> dict[str, Any]:
    """Parse stored JSON into a dict, returning an empty dict on trouble."""

    if not isinstance(text, str):
        return {}
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _optional_text(name: str, limit: int) -> str | None:
    """Read a trimmed query-string value, enforcing a length limit."""

    value = request.args.get(name, "").strip()
    if not value:
        return None
    if len(value) > limit:
        raise ApiError(f"{name} must be at most {limit} characters")
    return value


def _optional_bool(name: str) -> bool | None:
    """Read a true/false query-string value, rejecting anything else."""

    value = request.args.get(name, "").strip().lower()
    if not value:
        return None
    if value == "true":
        return True
    if value == "false":
        return False
    raise ApiError(f"{name} must be true or false")


def _parse_page(value: str | None) -> int:
    """Parse a 1-based page number, defaulting to the first page."""

    if value is None or not value.strip():
        return 1
    try:
        page = int(value)
    except ValueError as exc:
        raise ApiError("page must be a positive integer") from exc
    if page < 1 or page > MAX_PAGE:
        raise ApiError("page must be a positive integer")
    return page


def _body_text(value: object, name: str) -> str:
    """Read an optional body string, trimming it and enforcing a limit."""

    if value is None:
        return ""
    if not isinstance(value, str):
        raise ApiError(f"{name} must be a string")
    text = value.strip()
    if len(text) > MAX_TEXT_CHARS:
        raise ApiError(f"{name} must be at most {MAX_TEXT_CHARS} characters")
    return text


def _escape_like(value: str) -> str:
    """Escape LIKE wildcards so a search term is matched literally."""

    return (
        value.replace("\\", "\\\\")
        .replace("%", "\\%")
        .replace("_", "\\_")
    )


def _safe_csv_cell(value: object) -> str:
    """Prefix spreadsheet formulas so a CSV cannot execute them."""

    text = "" if value is None else str(value)
    if text.startswith(("=", "+", "-", "@")):
        return "'" + text
    return text
