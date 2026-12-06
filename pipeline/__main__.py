"""Command-line entry point for the Brasswork pipeline.

Stage 1 only validates lines and writes rejected.csv.  Later stages add
dedupe, rule checks and drafting while keeping the same command shape.
"""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

from pipeline.config import (
    APPLICATIONS_FILENAME,
    EXPORT_DATE,
    REJECTED_FILENAME,
)
from pipeline.loader import load_applications
from pipeline.writer import write_csv_atomic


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
            "Validate applications and write pipeline output files. "
            "Stage 1 writes rejected.csv; later stages add the rest."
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
        help="make no model calls; this is the only mode available in Stage 1",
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

    rejected_rows = [
        {
            "line_number": row.line_number,
            "application_id": row.application_id,
            "reason": row.reason,
        }
        for row in rejected
    ]
    try:
        write_csv_atomic(
            args.output / REJECTED_FILENAME,
            fieldnames=("line_number", "application_id", "reason"),
            rows=rejected_rows,
        )
    except OSError as exc:
        print(
            f"error: cannot write {args.output / REJECTED_FILENAME}: {exc}",
            file=sys.stderr,
        )
        return 2

    total_lines = len(applications) + len(rejected)
    print(
        "read "
        f"{total_lines} lines; rejected {len(rejected)}; "
        f"valid {len(applications)}; as-of {args.as_of.isoformat()}",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
