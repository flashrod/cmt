"""Command-line entry point for the Brasswork pipeline.

One run validates every line, keeps the latest submission per person, runs the
code-only rule checks, and asks a drafter for one note per current application.
`--offline` uses the deterministic keyword drafter; without it the model is
called, and each unusable reply falls back to the offline draft.
"""

from __future__ import annotations

import argparse
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from typing import Any

from pipeline import draft_llm
from pipeline.config import (
    APPLICATIONS_CURRENT_FILENAME,
    APPLICATIONS_FILENAME,
    AREAS_FILENAME,
    DRAFTS_FILENAME,
    EXPORT_DATE,
    REJECTED_FILENAME,
    RULE_CHECKS_FILENAME,
    SUPERSEDED_FILENAME,
)
from pipeline.dedupe import dedupe_applications
from pipeline.drafting import draft_application
from pipeline.loader import load_applications
from pipeline.rules import CHECK_ORDER, AreasError, load_areas, run_rule_checks
from pipeline.writer import write_csv_atomic, write_jsonl_atomic

MAX_WORKERS = 8
PROGRESS_EVERY = 10


def _parse_date(value: str) -> date:
    """Parse an ISO date for --as-of, returning argparse-friendly errors."""

    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            f"expected YYYY-MM-DD, got {value!r}"
        ) from exc


def _parse_workers(value: str) -> int:
    """Parse --workers, rejecting anything outside the safe range."""

    try:
        workers = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            f"expected an integer, got {value!r}"
        ) from exc
    if not 1 <= workers <= MAX_WORKERS:
        raise argparse.ArgumentTypeError(
            f"workers must be between 1 and {MAX_WORKERS}"
        )
    return workers


def _parse_interval(value: str) -> float:
    """Parse --request-interval, rejecting negative values."""

    try:
        seconds = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            f"expected seconds, got {value!r}"
        ) from exc
    if seconds < 0:
        raise argparse.ArgumentTypeError("interval cannot be negative")
    return seconds


def _draft_all(
    applications: list[Any],
    checks_by_application: dict[str, list[Any]],
    mode: str,
    area_names: dict[str, str],
    workers: int,
    config: draft_llm.LLMConfig | None,
    fallback_config: draft_llm.LLMConfig | None,
) -> list[dict[str, Any]]:
    """Draft every application in input order, logging progress to stderr.

    A worker pool is optional. With more than one worker a short pause is added
    before each call so free-tier endpoints are not hammered.
    """

    total = len(applications)
    drafts: list[dict[str, Any] | None] = [None] * total
    lock = threading.Lock()
    done = 0
    started = time.monotonic()

    def work(index: int) -> None:
        """Draft one application and record the progress."""

        nonlocal done
        application = applications[index]
        if mode == "llm" and workers > 1:
            time.sleep(draft_llm.REQUEST_DELAY_SECONDS)
        draft = draft_application(
            application,
            checks_by_application.get(application.application_id, []),
            mode,
            area_names,
            config,
            fallback_config,
        )
        with lock:
            drafts[index] = draft
            done += 1
            if done % PROGRESS_EVERY == 0 or done == total:
                elapsed = time.monotonic() - started
                print(
                    f"draft {done}/{total} in {elapsed:.1f}s",
                    file=sys.stderr,
                )

    if workers <= 1:
        for index in range(total):
            work(index)
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            list(pool.map(work, range(total)))

    return [draft for draft in drafts if draft is not None]


def main(argv: list[str] | None = None) -> int:
    """Run the pipeline CLI and return a process exit code."""

    parser = argparse.ArgumentParser(
        prog="python -m pipeline",
        description=(
            "Validate applications, keep the latest submission per person, "
            "run the code-only rule checks, and draft one note per current "
            "application."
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
        help="use the keyword drafter; no model calls and no API key needed",
    )
    parser.add_argument(
        "--as-of",
        type=_parse_date,
        default=EXPORT_DATE,
        help="reference date for age and induction rules (YYYY-MM-DD)",
    )
    parser.add_argument(
        "--workers",
        type=_parse_workers,
        default=1,
        help=f"parallel model calls, 1 to {MAX_WORKERS} (default 1)",
    )
    parser.add_argument(
        "--request-interval",
        type=_parse_interval,
        default=0.0,
        help=(
            "minimum seconds between model calls; about 4.5 on a 15/min "
            "free tier (default 0)"
        ),
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="log full prompts; off by default because they contain applicant text",
    )

    args = parser.parse_args(argv)

    # Check the model settings before reading any data, so a missing key fails
    # fast instead of halfway through a long run.
    llm_config: draft_llm.LLMConfig | None = None
    fallback_config: draft_llm.LLMConfig | None = None
    mode = "offline" if args.offline else "llm"
    if mode == "llm":
        try:
            llm_config, fallback_config = draft_llm.load_llm_configs()
        except draft_llm.LLMConfigError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        if fallback_config is not None:
            print(
                f"fallback LLM configured: {fallback_config.base_url} "
                f"(model {fallback_config.model})",
                file=sys.stderr,
            )

    draft_llm.log_prompts = args.verbose
    draft_llm.set_request_interval(args.request_interval)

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

    area_names = {
        key: area.name for key, area in areas_config.areas.items()
    }

    checks_by_application = {}
    checks = []
    for application in current:
        application_checks = run_rule_checks(
            application, areas_config, args.as_of
        )
        checks_by_application[application.application_id] = application_checks
        checks.extend(application_checks)
    checks.sort(
        key=lambda row: (
            row.application_id,
            row.area_id,
            CHECK_ORDER.get(row.check, 99),
        )
    )

    drafts = _draft_all(
        current,
        checks_by_application,
        mode,
        area_names,
        args.workers,
        llm_config,
        fallback_config,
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
        write_jsonl_atomic(
            args.output / DRAFTS_FILENAME,
            records=drafts,
        )
    except OSError as exc:
        print(f"error: cannot write output: {exc}", file=sys.stderr)
        return 2

    offline_count = sum(
        1 for draft in drafts if draft["drafted_by"] == "offline"
    )
    llm_count = sum(1 for draft in drafts if draft["drafted_by"] == "llm")
    fell_back = sum(
        1
        for draft in drafts
        if any(
            reason.startswith("drafting_error")
            or reason.startswith("llm_")
            for reason in draft["review_reasons"]
        )
    )
    needs_review = sum(1 for draft in drafts if draft["needs_review"])
    retries = draft_llm.STATS["retries"] if mode == "llm" else 0

    total_lines = len(applications) + len(rejected)
    print(
        f"read {total_lines} lines; rejected {len(rejected)}; "
        f"superseded {len(superseded)}; current {len(current)}; "
        f"rule checks {len(checks)}; drafts {len(drafts)}; "
        f"offline {offline_count}; llm {llm_count}; fell back {fell_back}; "
        f"retries {retries}; needs review {needs_review}; "
        f"as-of {args.as_of.isoformat()}",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
