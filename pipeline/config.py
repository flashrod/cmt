"""Shared constants for the pipeline.

All age and induction rules use EXPORT_DATE (or an explicit --as-of date),
never the machine's current date. That keeps runs reproducible.
"""

from __future__ import annotations

from datetime import date

# The data dictionary says every rule is judged on 1 December 2026.
EXPORT_DATE = date(2026, 12, 1)

# The only tags the drafting step may emit.
ALLOWED_TAGS = (
    "woodworking",
    "electronics",
    "3d_printing",
    "laser_cutting",
    "textiles",
    "metalwork",
    "software",
    "repair",
)

# Stable prefixes used in rejected.csv reasons.
REJECTION_CODES = (
    "invalid_json",
    "not_an_object",
    "missing_application_id",
    "duplicate_application_id",
    "missing_name",
    "missing_contact",
    "missing_requested_areas",
    "bad_field_type",
)

APPLICATIONS_FILENAME = "applications.jsonl"
AREAS_FILENAME = "areas.json"
REJECTED_FILENAME = "rejected.csv"
SUPERSEDED_FILENAME = "superseded.csv"
RULE_CHECKS_FILENAME = "rule_checks.csv"
DRAFTS_FILENAME = "drafts.jsonl"
APPLICATIONS_CURRENT_FILENAME = "applications_current.jsonl"
