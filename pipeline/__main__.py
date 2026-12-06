"""Command-line entry point for the Brasswork pipeline.

Stage 2 validates lines, groups repeat applicants and runs the code-only rule
checks. Drafting is added in Stage 3 with the same command shape.
"""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

from pipeline.config import (
    APPLICATIONS_CURRENT_FILENAME,
    APPLICATIONS_FILENAME,
    AREAS_FILENAME,
    EXPORT_DATE,
    REJECTED_FILENAME,
    RULE_CHECKS_FILENAME,
    SUPERSEDED_FILENAME,
)
from pipeline.dedupe import dedupe_applications
from pipeline.loader import load_applications
from pipeline.rules import CHECK_ORDER, AreasError, load_areas, run_rule_checks
from pipeline.writer import write_csv_atomic, write_jsonl_atomic


def _parse_date(value: str) -> date:
    """Parse an ISO date for --as-of, returning argparse-friendly errors."""

    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            f"expected YYYY-MM-DD, got {value!r}"
        ) from exc


def main(argv: list[str] | None = None) -> int:
    """Run the pipeline CLI and return a process exit code."""

    parser = argparse.ArgumentParser(
        prog="python -m pipeline",
        description=(
            "Validate applications, keep the latest submission per person, "
            "and run the code-only rule checks."
        ),
    )
    parser.add_argument(
        "--input",
        required=True,
        type=Path,
        help="folder containing applications.jsonl and areas.json",
    )
    parser.add_argument(
        "--output",
        required=True,
        type=Path,
        help="folder where output files are written",
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help="make no model calls; drafting is added in a later stage",
    )
    parser.add_argument(
        "--as-of",
        type=_parse_date,
        default=EXPORT_DATE,
        help="reference date for age and induction rules (YYYY-MM-DD)",
    )

    args = parser.parse_args(argv)

    if not args.input.is_dir():
        print(
            f"error: input folder does not exist: {args.input}",
            file=sys.stderr,
        )
        return 2

    try:
        args.output.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        print(
            f"error: cannot create output folder {args.output}: {exc}",
            file=sys.stderr,
        )
        return 2

    areas_path = args.input / AREAS_FILENAME
    try:
        areas_config = load_areas(areas_path)
    except AreasError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    applications_path = args.input / APPLICATIONS_FILENAME
    if applications_path.exists():
        try:
            applications, rejected = load_applications(applications_path)
        except OSError as exc:
            print(
                f"error: cannot read {applications_path}: {exc}",
                file=sys.stderr,
            )
            return 2
    else:
        print(
            f"warning: {applications_path} not found; treating input as empty",
            file=sys.stderr,
        )
        applications, rejected = [], []

    current, superseded = dedupe_applications(applications)

    checks = []
    for application in current:
        checks.extend(run_rule_checks(application, areas_config, args.as_of))
    checks.sort(
        key=lambda row: (
            row.application_id,
            row.area_id,
            CHECK_ORDER.get(row.check, 99),
        )
    )

    rejected_rows = [
        {
            "line_number": row.line_number,
            "application_id": row.application_id,
            "reason": row.reason,
        }
        for row in rejected
    ]
    superseded_rows = [
        {
            "application_id": row.application_id,
            "replaced_by": row.replaced_by,
        }
        for row in superseded
    ]
    check_rows = [
        {
            "application_id": row.application_id,
            "area_id": row.area_id,
            "check": row.check,
            "result": row.result,
            "detail": row.detail,
        }
        for row in checks
    ]

    try:
        write_csv_atomic(
            args.output / REJECTED_FILENAME,
            fieldnames=("line_number", "application_id", "reason"),
            rows=rejected_rows,
        )
        write_csv_atomic(
            args.output / SUPERSEDED_FILENAME,
            fieldnames=("application_id", "replaced_by"),
            rows=superseded_rows,
        )
        write_csv_atomic(
            args.output / RULE_CHECKS_FILENAME,
            fieldnames=("application_id", "area_id", "check", "result", "detail"),
            rows=check_rows,
        )
        write_jsonl_atomic(
            args.output / APPLICATIONS_CURRENT_FILENAME,
            records=[application.data for application in current],
        )
    except OSError as exc:
        print(f"error: cannot write output: {exc}", file=sys.stderr)
        return 2

    total_lines = len(applications) + len(rejected)
    print(
        f"read {total_lines} lines; rejected {len(rejected)}; "
        f"superseded {len(superseded)}; current {len(current)}; "
        f"rule checks {len(checks)}; as-of {args.as_of.isoformat()}",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
