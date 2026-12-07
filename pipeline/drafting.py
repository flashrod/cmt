"""Single entry point for drafting, used by the pipeline and the evaluation.

The function never raises for ordinary bad application data. If anything goes
wrong it returns a schema-valid draft with `needs_review` set and a reason, so
one difficult application cannot stop a run.
"""

from __future__ import annotations

from typing import Any

from pipeline.draft_llm import LLMConfig, build_llm_draft
from pipeline.draft_offline import build_offline_draft
from pipeline.draft_validate import finalise_draft
from pipeline.loader import Application
from pipeline.rules import RuleCheck


def draft_application(
    application: Application,
    checks: list[RuleCheck],
    mode: str,
    area_names: dict[str, str] | None = None,
    config: LLMConfig | None = None,
    fallback_config: LLMConfig | None = None,
) -> dict[str, Any]:
    """Return one validated draft in `offline` or `llm` mode.

    `area_names` maps normalised area ids to display names from areas.json. It
    only affects wording; it never changes a rule result. `config` is optional
    and lets a caller reuse one resolved connection setting for many drafts.
    `fallback_config` is an optional second endpoint used when the primary
    fails; drafts from it still read `drafted_by: llm`.
    """

    if mode not in ("offline", "llm"):
        raise ValueError(f"unknown drafting mode: {mode!r}")

    try:
        if mode == "offline":
            return _offline_draft(application, checks, area_names)
        return _llm_draft(application, checks, area_names, config, fallback_config)
    except Exception as exc:  # one bad application must not stop the run
        return _error_draft(application, exc)


def _offline_draft(
    application: Application,
    checks: list[RuleCheck],
    area_names: dict[str, str] | None,
) -> dict[str, Any]:
    """Draft with the deterministic keyword drafter and validate it."""

    raw = build_offline_draft(application, checks, area_names)
    return finalise_draft(
        raw,
        application,
        checks,
        drafted_by="offline",
        model="",
        area_names=area_names,
    )


def _llm_draft(
    application: Application,
    checks: list[RuleCheck],
    area_names: dict[str, str] | None,
    config: LLMConfig | None,
    fallback_config: LLMConfig | None,
) -> dict[str, Any]:
    """Draft with the model, falling back to offline when output is unusable.

    Tries the primary endpoint, then the fallback endpoint (if configured),
    before falling back to the offline drafter. The offline fallback keeps the
    run alive and says so in `review_reasons`. The `drafted_by` field then
    reads `offline`, so a fallback is never presented as model output.
    """

    result = build_llm_draft(
        application, checks, area_names, config, fallback_config
    )
    if result.draft is None:
        draft = _offline_draft(application, checks, area_names)
        _append_reason(draft, result.reason or "llm_unusable_output")
        return draft

    return finalise_draft(
        result.draft,
        application,
        checks,
        drafted_by="llm",
        model=result.model,
        area_names=area_names,
    )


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
