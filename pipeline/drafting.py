"""Single entry point for drafting, used by the pipeline and the evaluation.

The function never raises for ordinary bad application data. If anything goes
wrong it returns a schema-valid draft with `needs_review` set and a reason, so
one difficult application cannot stop a run.
"""

from __future__ import annotations

from typing import Any

from pipeline.draft_offline import build_offline_draft
from pipeline.draft_validate import finalise_draft
from pipeline.loader import Application
from pipeline.rules import RuleCheck


def draft_application(
    application: Application,
    checks: list[RuleCheck],
    mode: str,
    area_names: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Return one validated draft in `offline` or `llm` mode.

    `area_names` maps normalised area ids to display names from areas.json. It
    only affects wording; it never changes a rule result.
    """

    if mode not in ("offline", "llm"):
        raise ValueError(f"unknown drafting mode: {mode!r}")

    try:
        if mode == "offline":
            raw = build_offline_draft(application, checks, area_names)
            return finalise_draft(
                raw,
                application,
                checks,
                drafted_by="offline",
                model="",
                area_names=area_names,
            )

        # Stage 4 replaces this branch with the real model call. Until then the
        # honest behaviour is an offline draft that says the model was not used.
        raw = build_offline_draft(application, checks, area_names)
        draft = finalise_draft(
            raw,
            application,
            checks,
            drafted_by="offline",
            model="",
            area_names=area_names,
        )
        _append_reason(draft, "llm_drafting_not_available")
        return draft
    except Exception as exc:  # one bad application must not stop the run
        return _error_draft(application, exc)


def _append_reason(draft: dict[str, Any], reason: str) -> None:
    """Add a review reason and keep needs_review set."""

    if reason not in draft["review_reasons"]:
        draft["review_reasons"].append(reason)
    draft["needs_review"] = True


def _error_draft(application: Application, exc: Exception) -> dict[str, Any]:
    """Return a minimal valid draft when drafting itself failed.

    Only the exception type is recorded: the message could contain applicant
    text, which does not belong in a review reason.
    """

    return {
        "application_id": str(application.data.get("application_id", "")),
        "tags": [],
        "summary": (
            "Drafting failed in code; please read the original application."
        ),
        "suggested_areas": [],
        "evidence": [],
        "questions_for_staff": [],
        "needs_review": True,
        "review_reasons": [f"drafting_error: {type(exc).__name__}"],
        "drafted_by": "offline",
        "model": "",
    }
