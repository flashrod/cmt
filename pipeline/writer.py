"""Small, atomic CSV writer used by the pipeline."""

from __future__ import annotations

import csv
import json
import os
import tempfile
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence


def write_csv_atomic(
    path: Path,
    fieldnames: Sequence[str],
    rows: Iterable[Mapping[str, Any]],
) -> None:
    """Write a UTF-8 CSV to a temporary file, then replace the target.

    Writing atomically means a crash halfway through cannot leave a truncated
    output file that looks valid to the review app.  csv.DictWriter handles
    commas, quotes and newlines in applicant text correctly.
    """

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    file_descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.",
        suffix=".tmp",
        dir=path.parent,
    )

    try:
        with os.fdopen(
            file_descriptor, "w", encoding="utf-8", newline=""
        ) as handle:
            writer = csv.DictWriter(
                handle,
                fieldnames=list(fieldnames),
                extrasaction="ignore",
            )
            writer.writeheader()
            for row in rows:
                writer.writerow(row)
        os.replace(temporary_name, path)
    except Exception:
        # Clean up the temporary file if anything went wrong.
        try:
            os.unlink(temporary_name)
        except OSError:
            pass
        raise


def write_jsonl_atomic(
    path: Path,
    records: Iterable[Mapping[str, Any]],
) -> None:
    """Write one JSON object per line to a temporary file, then replace.

    JSON Lines is easier to keep intact than CSV for nested application data.
    `ensure_ascii=False` keeps applicant text readable; the file is UTF-8.
    """

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    file_descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.",
        suffix=".tmp",
        dir=path.parent,
    )

    try:
        with os.fdopen(
            file_descriptor, "w", encoding="utf-8", newline=""
        ) as handle:
            for record in records:
                handle.write(
                    json.dumps(record, ensure_ascii=False, sort_keys=False)
                )
                handle.write("\n")
        os.replace(temporary_name, path)
    except Exception:
        try:
            os.unlink(temporary_name)
        except OSError:
            pass
        raise
