"""Tests for the deterministic keyword drafter."""

from __future__ import annotations

import re

from pipeline.draft_offline import build_offline_draft
from pipeline.loader import Application
from pipeline.rules import RuleCheck


def make_application(
    experience: str = (
        "I solder small kits and build Arduino projects in my spare time."
    ),
    project_idea: str = "An LED lamp that reacts to music.",
    areas: tuple[str, ...] = ("elec",),
    channel: str = "web",
    guardian: object = None,
) -> Application:
    """Build an application for drafter tests."""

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
            "guardian": guardian,
            "requested_areas": list(areas),
            "availability": {
                "timezone": "Asia/Kolkata",
                "windows": [{"day": "Mon", "from": "17:00", "to": "20:00"}],
                "notes": "",
            },
            "experience": experience,
            "project_idea": project_idea,
            "inductions": [],
        },
    )


def make_check(
    area_id: str = "elec",
    check: str = "area_open",
    result: str = "pass",
    detail: str = "status open",
) -> RuleCheck:
    """Build one rule result for a drafter test."""

    return RuleCheck(
        application_id="APP-1",
        area_id=area_id,
        check=check,
        result=result,
        detail=detail,
    )


def passing_checks() -> list[RuleCheck]:
    """Return a full set of passing checks for ELEC."""

    return [
        make_check("elec", "area_open", "pass", "status open"),
        make_check("elec", "age", "pass", "age 26 on 2026-12-01; min_age 12"),
        make_check(
            "elec",
            "induction",
            "pass",
            "IND-ELEC completed 2026-06-01; valid until 2027-06-01",
        ),
        make_check(
            "elec",
            "availability",
            "pass",
            "Mon 17:00-20:00 Asia/Kolkata overlaps Mon 17:00-20:00 "
            "Asia/Kolkata (180 min)",
        ),
    ]


def test_keyword_tags_are_allowed_sorted_and_deduplicated() -> None:
    application = make_application(
        experience="I solder, write Python and weld. I also solder.",
        project_idea="An Arduino lamp.",
    )

    draft = build_offline_draft(application, passing_checks())

    assert draft["tags"] == ["electronics", "metalwork", "software"]


def test_negated_keyword_is_ignored() -> None:
    application = make_application(
        experience="I don't want to do woodwork at all, I want to learn to sew.",
        project_idea="A jacket.",
    )

    draft = build_offline_draft(application, passing_checks())

    assert "woodworking" not in draft["tags"]
    assert "textiles" in draft["tags"]


def test_contrasted_keyword_before_only_want_to_is_ignored() -> None:
    application = make_application(
        experience="Software is my day job, so here I only want to weld.",
        project_idea="A steel side table.",
    )

    draft = build_offline_draft(application, passing_checks())

    assert "software" not in draft["tags"]
    assert "metalwork" in draft["tags"]


def test_requested_areas_are_a_fallback_only() -> None:
    application = make_application(
        experience="I enjoy making things.",
        project_idea="Something useful for my room.",
        areas=("wood",),
    )

    draft = build_offline_draft(application, passing_checks())

    assert draft["tags"] == ["woodworking"]


def test_unmapped_area_and_no_keywords_gives_no_tags() -> None:
    application = make_application(
        experience="I enjoy making things.",
        project_idea="Something useful.",
        areas=("robotics",),
    )

    draft = build_offline_draft(application, passing_checks())

    assert draft["tags"] == []


def test_evidence_quotes_are_exact_and_bounded() -> None:
    experience = (
        "First I learned to solder. "
        + "Then I built a very long Arduino project that ran for weeks "
        + "with sensors, lights and a small display. "
        * 3
    )
    project = "A lamp."
    application = make_application(experience=experience, project_idea=project)

    draft = build_offline_draft(application, passing_checks())

    assert 1 <= len(draft["evidence"]) <= 3
    for item in draft["evidence"]:
        assert item["field"] in ("experience", "project_idea")
        assert item["quote"] in application.data[item["field"]]
        assert len(item["quote"]) <= 200


def test_summary_is_factual_short_and_has_no_decision_language() -> None:
    application = make_application(areas=("elec", "wood"))

    draft = build_offline_draft(application, passing_checks())

    summary = draft["summary"]
    assert summary.startswith("Requests access to")
    assert "electronics bench" not in summary  # no area_names passed
    assert "elec" in summary
    assert len(summary) <= 300
    assert not re.search(
        r"\b(approve|approved|reject|rejected|accept|accepted|recommend)\b",
        summary,
        re.IGNORECASE,
    )


def test_area_names_are_used_in_the_summary() -> None:
    application = make_application(areas=("elec",))

    draft = build_offline_draft(
        application, passing_checks(), {"elec": "Electronics bench"}
    )

    assert "Electronics bench" in draft["summary"]


def test_suggested_areas_are_requested_and_evidence_backed() -> None:
    application = make_application(
        experience="I solder small kits.",
        project_idea="A lamp.",
        areas=("elec", "wood"),
    )

    draft = build_offline_draft(application, passing_checks())

    assert [item["area_id"] for item in draft["suggested_areas"]] == ["elec"]
    assert "solder" in draft["suggested_areas"][0]["reason"]


def test_questions_follow_rule_results() -> None:
    checks = [
        make_check("robotics", "area_open", "unclear", "unknown area id"),
        make_check(
            "elec", "age", "fail",
            "age 14 on 2026-12-01; min_age 12; "
            "guardian_below 16; no guardian named",
        ),
        make_check(
            "elec", "induction", "fail", "no IND-ELEC induction on record"
        ),
        make_check("elec", "availability", "unclear", "timezone missing"),
    ]

    draft = build_offline_draft(make_application(), checks)
    questions = draft["questions_for_staff"]

    assert any("robotics" in question for question in questions)
    assert "Who is the applicant's named guardian?" in questions
    assert any("induction" in question for question in questions)
    assert "Which time zone are the availability windows in?" in questions


def test_empty_text_is_flagged_in_final_validation() -> None:
    from pipeline.drafting import draft_application

    application = make_application(
        experience="", project_idea="", areas=("robotics",)
    )

    draft = draft_application(application, passing_checks(), "offline")

    assert draft["needs_review"] is True
    assert "free_text_very_short" in draft["review_reasons"]
    assert "no_tags_assigned" in draft["review_reasons"]


def test_paper_channel_with_sparse_text_is_flagged() -> None:
    from pipeline.drafting import draft_application

    application = make_application(
        experience="", project_idea="", channel="paper"
    )

    draft = draft_application(application, [], "offline")

    assert "paper_channel_sparse_text" in draft["review_reasons"]


def test_guardian_required_and_unknown_area_are_flagged() -> None:
    from pipeline.drafting import draft_application

    checks = [
        make_check("robotics", "area_open", "unclear", "unknown area id"),
        make_check(
            "elec", "age", "pass",
            "age 14 on 2026-12-01; min_age 12; "
            "guardian_below 16; guardian named",
        ),
    ]

    draft = draft_application(make_application(), checks, "offline")

    assert "guardian_required" in draft["review_reasons"]
    assert "unknown_area_requested" in draft["review_reasons"]


def test_clean_application_is_not_flagged() -> None:
    from pipeline.drafting import draft_application

    application = make_application(
        experience=(
            "I solder small kits and build Arduino projects in my spare time."
        ),
        project_idea="An LED lamp that reacts to music.",
    )

    draft = draft_application(application, passing_checks(), "offline")

    assert draft["tags"]
    assert draft["evidence"]
    assert draft["needs_review"] is False
    assert draft["review_reasons"] == []
