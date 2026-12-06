"""Tests for the drafting entry point and the shared draft validator."""

from __future__ import annotations

import socket

import pytest

from pipeline.config import ALLOWED_TAGS
from pipeline.draft_validate import finalise_draft
from pipeline.drafting import draft_application
from pipeline.loader import Application
from pipeline.rules import RuleCheck

SCHEMA_KEYS = {
    "application_id",
    "tags",
    "summary",
    "suggested_areas",
    "evidence",
    "questions_for_staff",
    "needs_review",
    "review_reasons",
    "drafted_by",
    "model",
}


def make_application(
    experience: str = (
        "I solder small kits and build Arduino projects in my spare time."
    ),
    project_idea: str = "An LED lamp that reacts to music.",
    areas: tuple[str, ...] = ("elec",),
    channel: str = "web",
) -> Application:
    """Build an application for drafting tests."""

    return Application(
        line_number=1,
        application_id="APP-1",
        data={
            "application_id": "APP-1",
            "channel": channel,
            "applicant": {
                "name": "Test Person",
                "email": "test@example.com",
                "phone": "",
                "date_of_birth": "2000-01-01",
            },
            "guardian": None,
            "requested_areas": list(areas),
            "availability": {"timezone": "Asia/Kolkata", "windows": []},
            "experience": experience,
            "project_idea": project_idea,
            "inductions": [],
        },
    )


def passing_checks() -> list[RuleCheck]:
    """Return a full set of passing checks for ELEC."""

    return [
        RuleCheck("APP-1", "elec", "area_open", "pass", "status open"),
        RuleCheck("APP-1", "elec", "age", "pass", "age 26 on 2026-12-01"),
        RuleCheck(
            "APP-1", "elec", "induction", "pass", "valid until 2027-06-01"
        ),
        RuleCheck(
            "APP-1", "elec", "availability", "pass", "180 min overlap"
        ),
    ]


def raw_draft(**overrides: object) -> dict[str, object]:
    """Return a valid raw draft, with selected fields overridden."""

    draft: dict[str, object] = {
        "application_id": "APP-1",
        "tags": ["electronics"],
        "summary": "Requests access to elec. The free text mentions electronics.",
        "suggested_areas": [{"area_id": "elec", "reason": "Text mentions solder."}],
        "evidence": [{"field": "experience", "quote": "I solder small kits"}],
        "questions_for_staff": [],
        "needs_review": False,
        "review_reasons": [],
    }
    draft.update(overrides)
    return draft


def test_offline_draft_matches_the_schema() -> None:
    draft = draft_application(make_application(), passing_checks(), "offline")

    assert set(draft) == SCHEMA_KEYS
    assert draft["drafted_by"] == "offline"
    assert draft["model"] == ""
    assert isinstance(draft["needs_review"], bool)
    assert all(tag in ALLOWED_TAGS for tag in draft["tags"])


def test_decision_sentences_are_removed_from_the_summary() -> None:
    draft = finalise_draft(
        raw_draft(
            summary=(
                "We should approve this applicant. "
                "The free text mentions electronics. Extra sentence."
            )
        ),
        make_application(),
        passing_checks(),
        drafted_by="llm",
        model="test-model",
    )

    assert "approve" not in draft["summary"].lower()
    assert draft["summary"].startswith("The free text mentions electronics.")


def test_summary_falls_back_when_every_sentence_is_decision_language() -> None:
    draft = finalise_draft(
        raw_draft(summary="This applicant should be accepted."),
        make_application(),
        passing_checks(),
        drafted_by="llm",
        model="test-model",
    )

    assert draft["summary"].startswith("Requests access to")


def test_summary_is_limited_to_two_sentences_and_300_characters() -> None:
    long_sentence = "The applicant describes a project. " * 20
    draft = finalise_draft(
        raw_draft(summary="One. Two. Three. Four. " + long_sentence),
        make_application(),
        passing_checks(),
        drafted_by="llm",
        model="test-model",
    )

    assert len(draft["summary"]) <= 300
    assert draft["summary"].count(".") <= 2


def test_unknown_tags_are_dropped_with_a_reason() -> None:
    draft = finalise_draft(
        raw_draft(tags=["electronics", "magic", "electronics"]),
        make_application(),
        passing_checks(),
        drafted_by="llm",
        model="test-model",
    )

    assert draft["tags"] == ["electronics"]
    assert any(reason.startswith("dropped_tags:") for reason in draft["review_reasons"])
    assert "magic" in " ".join(draft["review_reasons"])


def test_fake_and_oversized_evidence_is_dropped() -> None:
    application = make_application(
        experience="I solder small kits.", project_idea="A lamp."
    )
    oversized = "I solder small kits." + ("x" * 200)
    application.data["experience"] = oversized

    draft = finalise_draft(
        raw_draft(
            evidence=[
                {"field": "experience", "quote": "I solder small kits."},
                {"field": "experience", "quote": "I do not do this"},
                {"field": "project_idea", "quote": oversized},
                {"field": "name", "quote": "Test Person"},
            ]
        ),
        application,
        passing_checks(),
        drafted_by="llm",
        model="test-model",
    )

    assert draft["evidence"] == [
        {"field": "experience", "quote": "I solder small kits."}
    ]


def test_suggested_areas_must_be_known_and_requested() -> None:
    draft = finalise_draft(
        raw_draft(
            suggested_areas=[
                {"area_id": "elec", "reason": "Requested."},
                {"area_id": "wood", "reason": "Not requested."},
                {"area_id": "robotics", "reason": "Unknown."},
            ]
        ),
        make_application(areas=("elec",)),
        passing_checks(),
        drafted_by="llm",
        model="test-model",
        area_names={"elec": "Electronics bench", "wood": "Woodshop"},
    )

    assert draft["suggested_areas"] == [
        {"area_id": "elec", "reason": "Requested."}
    ]


def test_rule_failure_sets_needs_review_even_when_the_drafter_says_no() -> None:
    checks = [
        RuleCheck(
            "APP-1",
            "elec",
            "induction",
            "fail",
            "no IND-ELEC induction on record",
        )
    ]
    draft = draft_application(make_application(), checks, "offline")

    assert draft["needs_review"] is True
    assert "rule fail: elec/induction" in draft["review_reasons"]


def test_drafter_can_raise_the_flag_but_not_lower_it() -> None:
    checks = passing_checks()
    draft = finalise_draft(
        raw_draft(needs_review=True, review_reasons=[]),
        make_application(),
        checks,
        drafted_by="llm",
        model="test-model",
    )

    assert draft["needs_review"] is True
    assert draft["review_reasons"] == ["flagged for review by the drafter"]


def test_offline_drafting_makes_no_network_calls(monkeypatch: pytest.MonkeyPatch) -> None:
    def blocked_socket(*args: object, **kwargs: object) -> None:
        raise AssertionError("offline drafting tried to open a socket")

    monkeypatch.setattr(socket, "socket", blocked_socket)

    draft = draft_application(make_application(), passing_checks(), "offline")

    assert draft["drafted_by"] == "offline"


def test_drafting_error_returns_a_valid_flagged_draft(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import pipeline.drafting as drafting_module

    def explode(*args: object, **kwargs: object) -> None:
        raise RuntimeError("boom")

    monkeypatch.setattr(drafting_module, "build_offline_draft", explode)

    draft = draft_application(make_application(), passing_checks(), "offline")

    assert set(draft) == SCHEMA_KEYS
    assert draft["needs_review"] is True
    assert draft["review_reasons"] == ["drafting_error: RuntimeError"]


def test_unknown_mode_is_rejected() -> None:
    with pytest.raises(ValueError, match="unknown drafting mode"):
        draft_application(make_application(), [], "magic")


def test_malformed_application_data_does_not_raise() -> None:
    application = Application(
        line_number=1,
        application_id="APP-1",
        data={
            "application_id": "APP-1",
            "applicant": None,
            "experience": 42,
            "project_idea": None,
            "requested_areas": [],
        },
    )

    draft = draft_application(application, [], "offline")

    assert set(draft) == SCHEMA_KEYS
    assert draft["needs_review"] is True
