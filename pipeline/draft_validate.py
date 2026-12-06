"""Validate and repair a draft so it always matches the output schema.

Both drafters go through this module, so the guarantees do not depend on the
model behaving. Code owns the tags, the evidence quotes, the suggested areas
and the `needs_review` floor; the drafter can add reasons but can never remove
one that code set.
"""

from __future__ import annotations

import re
from typing import Any

from pipeline.config import ALLOWED_TAGS
from pipeline.loader import Application
from pipeline.rules import RuleCheck

MAX_SUMMARY_CHARS = 300
MAX_EVIDENCE_ITEMS = 3
MAX_EVIDENCE_CHARS = 200
MAX_QUESTIONS = 8
MAX_REASONS = 20
MIN_FREE_TEXT_CHARS = 40

_DECISION_RE = re.compile(
    r"\b(?:approve[ds]?|reject(?:ed|s)?|accept(?:ed|s)?|"
    r"recommend(?:ed|s|ation)?|should be accepted|should be rejected)\b",
    re.IGNORECASE,
)
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")
_WHITESPACE_RE = re.compile(r"\s+")


def finalise_draft(
    raw: dict[str, Any],
    application: Application,
    checks: list[RuleCheck],
    drafted_by: str,
    model: str,
    area_names: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Return a schema-valid draft, with code-applied floors and repairs.

    `raw` may come from the offline drafter or from a model. Only values that
    can be checked in code survive: allowed tags, exact evidence substrings,
    requested/known areas, and a summary without decision language.
    """

    data = application.data
    requested = [
        area
        for area in data.get("requested_areas", [])
        if isinstance(area, str)
    ]
    known = set(area_names) if area_names is not None else set(requested)

    tags, tag_reasons = _clean_tags(raw.get("tags"))
    summary, summary_repaired = _clean_summary(
        raw.get("summary"), _fallback_summary(application, area_names)
    )
    evidence = _clean_evidence(raw.get("evidence"), application)
    suggested = _clean_suggested_areas(
        raw.get("suggested_areas"), requested, known
    )
    questions = _clean_string_list(raw.get("questions_for_staff"), MAX_QUESTIONS)
    reasons = _clean_string_list(raw.get("review_reasons"), MAX_REASONS)
    reasons.extend(tag_reasons)

    repairs = _repairs(raw, summary_repaired, evidence, suggested)
    if drafted_by == "llm" and repairs:
        reasons.append("model_output_repaired: " + ", ".join(repairs))

    needs_review = bool(raw.get("needs_review"))

    draft: dict[str, Any] = {
        "application_id": str(data.get("application_id", "")),
        "tags": tags,
        "summary": summary,
        "suggested_areas": suggested,
        "evidence": evidence,
        "questions_for_staff": questions,
        "needs_review": needs_review,
        "review_reasons": reasons,
        "drafted_by": drafted_by,
        "model": model,
    }

    _apply_review_floor(draft, application, checks)
    return draft


def _clean_tags(value: object) -> tuple[list[str], list[str]]:
    """Keep only allowed tags; report anything that was dropped."""

    if not isinstance(value, list):
        return [], []

    kept: set[str] = set()
    dropped: set[str] = set()
    for item in value:
        if isinstance(item, str) and item in ALLOWED_TAGS:
            kept.add(item)
        elif isinstance(item, str) and item.strip():
            dropped.add(item.strip())

    reasons = []
    if dropped:
        reasons.append("dropped_tags: " + ", ".join(sorted(dropped)))
    return sorted(kept), reasons


def _clean_summary(value: object, fallback: str) -> tuple[str, bool]:
    """Drop sentences with decision language, then limit to two sentences.

    Returns the summary and whether it had to be changed at all, so a repaired
    model draft can be flagged for a person.
    """

    original = value.strip() if isinstance(value, str) else ""
    normalised = _WHITESPACE_RE.sub(" ", original).strip()
    if not normalised:
        return fallback, True

    sentences = _SENTENCE_SPLIT_RE.split(normalised)
    kept = [sentence for sentence in sentences if not _DECISION_RE.search(sentence)]
    text = " ".join(kept[:2]).strip()
    if len(text) > MAX_SUMMARY_CHARS:
        text = _truncate_at_word(text, MAX_SUMMARY_CHARS)
    if not text:
        return fallback, True
    return text, text != normalised


def _clean_evidence(
    value: object, application: Application
) -> list[dict[str, str]]:
    """Keep at most three evidence items whose quote is an exact substring."""

    if not isinstance(value, list):
        return []

    evidence: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()

    for item in value:
        if not isinstance(item, dict):
            continue
        field = item.get("field")
        quote = item.get("quote")
        if field not in ("experience", "project_idea"):
            continue
        if not isinstance(quote, str):
            continue

        quote = quote.strip()
        if not quote or len(quote) > MAX_EVIDENCE_CHARS:
            continue

        raw_text = application.data.get(field)
        if not isinstance(raw_text, str) or quote not in raw_text:
            continue

        key = (field, quote)
        if key in seen:
            continue
        seen.add(key)
        evidence.append({"field": field, "quote": quote})
        if len(evidence) == MAX_EVIDENCE_ITEMS:
            break

    return evidence


def _clean_suggested_areas(
    value: object,
    requested: list[str],
    known: set[str],
) -> list[dict[str, str]]:
    """Keep only suggested areas that are known and were requested."""

    if not isinstance(value, list):
        return []

    allowed = set(requested) & known
    suggested: list[dict[str, str]] = []
    seen: set[str] = set()

    for item in value:
        if not isinstance(item, dict):
            continue
        area_id = item.get("area_id")
        reason = item.get("reason")
        if not isinstance(area_id, str) or area_id not in allowed:
            continue
        if area_id in seen:
            continue
        seen.add(area_id)
        suggested.append(
            {
                "area_id": area_id,
                "reason": reason.strip() if isinstance(reason, str) and reason.strip() else "requested area",
            }
        )
    return suggested


def _repairs(
    raw: dict[str, Any],
    summary_repaired: bool,
    evidence: list[dict[str, str]],
    suggested: list[dict[str, str]],
) -> list[str]:
    """Name the parts of a model draft that code had to change."""

    notes: list[str] = []
    if summary_repaired:
        notes.append("summary")

    raw_evidence = raw.get("evidence")
    if not isinstance(raw_evidence, list) or len(evidence) != len(raw_evidence):
        notes.append("evidence")

    raw_suggested = raw.get("suggested_areas")
    if not isinstance(raw_suggested, list) or len(suggested) != len(
        raw_suggested
    ):
        notes.append("suggested_areas")

    return notes


def _clean_string_list(value: object, limit: int) -> list[str]:
    """Keep non-empty strings, remove duplicates and cap the list length."""

    if not isinstance(value, list):
        return []

    cleaned: list[str] = []
    seen: set[str] = set()
    for item in value:
        if not isinstance(item, str):
            continue
        text = _WHITESPACE_RE.sub(" ", item).strip()
        if not text or text in seen:
            continue
        seen.add(text)
        cleaned.append(text)
        if len(cleaned) == limit:
            break
    return cleaned


def _apply_review_floor(
    draft: dict[str, Any],
    application: Application,
    checks: list[RuleCheck],
) -> None:
    """Set needs_review from code facts; a drafter can never lower it."""

    reasons: list[str] = list(draft["review_reasons"])

    for check in checks:
        if check.result in ("fail", "unclear"):
            reasons.append(f"rule {check.result}: {check.area_id}/{check.check}")

    text = _combined_free_text(application)
    if len(_WHITESPACE_RE.sub("", text)) < MIN_FREE_TEXT_CHARS:
        reasons.append("free_text_very_short")

    if not draft["tags"]:
        reasons.append("no_tags_assigned")

    if any(
        check.check == "age" and "guardian_below" in check.detail
        for check in checks
    ):
        reasons.append("guardian_required")

    if any(
        check.check == "area_open"
        and check.result == "unclear"
        and "unknown area id" in check.detail
        for check in checks
    ):
        reasons.append("unknown_area_requested")

    if (
        application.data.get("channel") == "paper"
        and len(_WHITESPACE_RE.sub("", text)) < MIN_FREE_TEXT_CHARS
    ):
        reasons.append("paper_channel_sparse_text")

    if draft["needs_review"] and not reasons:
        reasons.append("flagged for review by the drafter")

    unique: list[str] = []
    for reason in reasons:
        if reason not in unique:
            unique.append(reason)

    draft["review_reasons"] = unique[:MAX_REASONS]
    draft["needs_review"] = bool(unique)


def _combined_free_text(application: Application) -> str:
    """Join the two free-text fields, ignoring non-string values."""

    parts = []
    for field in ("experience", "project_idea"):
        value = application.data.get(field)
        if isinstance(value, str):
            parts.append(value)
    return " ".join(parts)


def _fallback_summary(
    application: Application, area_names: dict[str, str] | None
) -> str:
    """Build a factual summary from requested areas when a draft has none."""

    labels = [
        (area_names or {}).get(area, area)
        for area in application.data.get("requested_areas", [])
        if isinstance(area, str)
    ]
    if not labels:
        return "No areas were requested."
    return f"Requests access to {_join_words(labels)}."


def _truncate_at_word(text: str, limit: int) -> str:
    """Trim to `limit` characters without cutting a word in half."""

    if len(text) <= limit:
        return text
    cut = text[:limit].rstrip()
    space = cut.rfind(" ")
    if space > limit // 2:
        cut = cut[:space].rstrip()
    return cut


def _join_words(values: list[str]) -> str:
    """Join a short list with commas and a final 'and'."""

    if len(values) == 1:
        return values[0]
    if len(values) == 2:
        return f"{values[0]} and {values[1]}"
    return ", ".join(values[:-1]) + f" and {values[-1]}"
