"""Deterministic offline drafter.

No network, no randomness, no clock. Tags come from whole-word keyword matches
in the two free-text fields, with requested areas used only as a fallback when
the text gives nothing. Evidence quotes are exact substrings of the raw field,
and the summary is a template filled with facts already in the application.
"""

from __future__ import annotations

import re
from typing import Any

from pipeline.config import ALLOWED_TAGS
from pipeline.loader import Application
from pipeline.rules import RuleCheck

# Keyword and phrase lists per tag. Whole-word matching means "print" does not
# match "printer", so related forms are listed explicitly. The lists are
# deliberately modest: the labelled sample is only 30 items and memorising it
# would not generalise.
TAG_KEYWORDS: dict[str, tuple[str, ...]] = {
    "woodworking": (
        "wood",
        "wooden",
        "woodwork",
        "woodworking",
        "carpentry",
        "carpenter",
        "joinery",
        "chisel",
        "lathe",
        "saw",
        "sanding",
        "shelf",
        "shelves",
        "bookshelf",
        "workbench",
        "cabinet",
        "furniture",
        "timber",
        "picture frame",
        "picture frames",
        "toy chest",
    ),
    "electronics": (
        "electronics",
        "electronic",
        "solder",
        "soldering",
        "soldered",
        "arduino",
        "pcb",
        "circuit",
        "circuits",
        "breadboard",
        "wiring",
        "voltage",
        "oscilloscope",
        "microcontroller",
        "battery",
        "radio",
        "radios",
        "led lamp",
        "led strip",
        "leds",
    ),
    "3d_printing": (
        "3d",
        "3d printing",
        "3d printer",
        "printer",
        "printers",
        "printing",
        "print",
        "prints",
        "filament",
        "slicer",
        "cad",
        "keyring",
        "keyrings",
        "bracket",
        "brackets",
        "replacement part",
        "replacement parts",
        "extruder",
        "stl",
    ),
    "laser_cutting": (
        "laser",
        "lasers",
        "laser cutter",
        "laser cutting",
        "engraving",
        "engrave",
        "vector",
        "dxf",
        "acrylic",
        "plywood",
        "etching",
    ),
    "textiles": (
        "sew",
        "sewing",
        "sewn",
        "fabric",
        "fabrics",
        "textile",
        "textiles",
        "knit",
        "knitting",
        "knitted",
        "embroidery",
        "embroider",
        "quilt",
        "quilting",
        "loom",
        "pattern cutting",
        "sewing machine",
        "jacket",
        "garment",
        "garments",
        "crochet",
        "t-shirt",
        "t-shirts",
        "weaving",
    ),
    "metalwork": (
        "weld",
        "welding",
        "welded",
        "mig",
        "tig",
        "forge",
        "forging",
        "anvil",
        "metal",
        "metals",
        "steel",
        "aluminium",
        "aluminum",
        "brass",
        "fabrication",
        "fabricate",
        "grill",
        "barbecue",
        "lathe",
        "iron",
        "casting",
    ),
    "software": (
        "python",
        "javascript",
        "typescript",
        "java",
        "code",
        "coding",
        "program",
        "programmer",
        "programming",
        "software",
        "script",
        "scripts",
        "firmware",
        "automation",
        "home-automation",
        "raspberry pi",
        "api",
        "dashboard",
        "algorithm",
        "database",
        "web app",
        "website",
    ),
    "repair": (
        "repair",
        "repairs",
        "repaired",
        "repairing",
        "fix",
        "fixes",
        "fixed",
        "fixing",
        "mend",
        "mends",
        "mended",
        "restore",
        "restores",
        "restored",
        "restoring",
        "broken",
        "salvage",
        "refurbish",
        "back to life",
        "reparar",
        "arreglar",
        "roto",
        "rota",
    ),
}

AREA_TAGS = {
    "wood": "woodworking",
    "elec": "electronics",
    "print3d": "3d_printing",
    "laser": "laser_cutting",
    "text": "textiles",
    "metal": "metalwork",
}

MAX_QUESTIONS = 8

_NEGATION_RE = re.compile(
    r"\b(?:not|no|never|don'?t|doesn'?t|didn'?t|isn'?t|aren'?t|without)\b",
    re.IGNORECASE,
)
_ONLY_RE = re.compile(
    r"\b(?:only want to|only here to|only interested in)\b",
    re.IGNORECASE,
)
_WHITESPACE_RE = re.compile(r"\s+")


def build_offline_draft(
    application: Application,
    checks: list[RuleCheck],
    area_names: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Build a draft from keywords, requested areas and rule results."""

    texts = _free_text(application)
    keyword_hits = _keyword_hits(texts)

    tags = sorted(keyword_hits)
    if not tags:
        tags = _tags_from_requested_areas(application)
    tags = sorted(tag for tag in tags if tag in ALLOWED_TAGS)

    evidence = _build_evidence(texts, keyword_hits)
    suggested = _build_suggested_areas(
        application, keyword_hits, tags, area_names
    )
    questions = _build_questions(checks)
    summary = _build_summary(application, tags, area_names)

    return {
        "application_id": str(application.data.get("application_id", "")),
        "tags": tags,
        "summary": summary,
        "suggested_areas": suggested,
        "evidence": evidence,
        "questions_for_staff": questions,
        "needs_review": False,
        "review_reasons": [],
        "drafted_by": "offline",
        "model": "",
    }


def _free_text(application: Application) -> dict[str, str]:
    """Return the two free-text fields as strings, even when malformed."""

    texts: dict[str, str] = {}
    for field in ("experience", "project_idea"):
        value = application.data.get(field)
        texts[field] = value if isinstance(value, str) else ""
    return texts


def _keyword_hits(
    texts: dict[str, str],
) -> dict[str, tuple[str, str, re.Match[str]]]:
    """Return, per tag, the first relevant keyword, its field and its match."""

    hits: dict[str, tuple[str, str, re.Match[str]]] = {}
    for tag in ALLOWED_TAGS:
        for keyword in TAG_KEYWORDS.get(tag, ()):
            for field in ("experience", "project_idea"):
                match = _first_relevant_match(texts[field], keyword)
                if match is not None:
                    hits[tag] = (keyword, field, match)
                    break
            if tag in hits:
                break
    return hits


def _tags_from_requested_areas(application: Application) -> list[str]:
    """Use requested areas as a weaker fallback signal for tags."""

    tags: list[str] = []
    for area in application.data.get("requested_areas", []):
        if not isinstance(area, str):
            continue
        tag = AREA_TAGS.get(area)
        if tag is not None and tag not in tags:
            tags.append(tag)
    return tags


def _build_evidence(
    texts: dict[str, str],
    keyword_hits: dict[str, tuple[str, str, re.Match[str]]],
) -> list[dict[str, str]]:
    """Take up to three exact quotes, in allowed-tag order."""

    evidence: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()

    for tag in ALLOWED_TAGS:
        hit = keyword_hits.get(tag)
        if hit is None:
            continue
        _, field, match = hit
        quote = _quote_around(texts[field], match)
        if not quote:
            continue
        key = (field, quote)
        if key in seen:
            continue
        seen.add(key)
        evidence.append({"field": field, "quote": quote})
        if len(evidence) == 3:
            break

    return evidence


def _build_suggested_areas(
    application: Application,
    keyword_hits: dict[str, tuple[str, str, re.Match[str]]],
    tags: list[str],
    area_names: dict[str, str] | None,
) -> list[dict[str, str]]:
    """Suggest only requested areas that have keyword evidence."""

    suggested: list[dict[str, str]] = []
    seen: set[str] = set()

    for area in application.data.get("requested_areas", []):
        if not isinstance(area, str) or area in seen:
            continue
        tag = AREA_TAGS.get(area)
        if tag is None or tag not in tags or tag not in keyword_hits:
            continue
        keyword = keyword_hits[tag][0]
        seen.add(area)
        suggested.append(
            {
                "area_id": area,
                "reason": f"Text mentions {keyword.lower()}.",
            }
        )
    return suggested


def _build_questions(checks: list[RuleCheck]) -> list[str]:
    """Turn fail/unclear rule results into short questions for staff."""

    questions: list[str] = []
    seen: set[str] = set()

    for check in checks:
        if check.result == "pass":
            continue

        question = _question_for_check(check)
        if question is None or question in seen:
            continue
        seen.add(question)
        questions.append(question)
        if len(questions) == MAX_QUESTIONS:
            break

    return questions


def _question_for_check(check: RuleCheck) -> str | None:
    """Return one question for a failing or unclear check."""

    if check.check == "area_open":
        if check.result == "unclear":
            return f"Which area did the applicant mean by {check.area_id}?"
        return f"{check.area_id} is not open; which area should staff discuss instead?"

    if check.check == "age":
        if check.result == "unclear":
            return "Please confirm the applicant's date of birth."
        if "no guardian named" in check.detail:
            return "Who is the applicant's named guardian?"
        return f"Please confirm the minimum age for {check.area_id}."

    if check.check == "induction":
        if check.result == "unclear":
            return "Please confirm the induction completion date."
        return f"Which induction does the applicant need for {check.area_id}?"

    if check.check == "availability":
        if check.result == "unclear":
            if "timezone" in check.detail:
                return "Which time zone are the availability windows in?"
            return "Please confirm the applicant's availability."
        return f"Can the applicant attend an open slot for {check.area_id}?"

    return None


def _build_summary(
    application: Application,
    tags: list[str],
    area_names: dict[str, str] | None,
) -> str:
    """Fill a two-sentence template from requested areas and tags."""

    labels = [
        (area_names or {}).get(area, area)
        for area in application.data.get("requested_areas", [])
        if isinstance(area, str)
    ]

    if labels:
        first = f"Requests access to {_join_words(labels)}."
    else:
        first = "No areas were requested."

    if tags:
        tag_phrase = _join_words([tag.replace("_", " ") for tag in tags])
        second = f"The free text mentions {tag_phrase}."
    else:
        second = "The free text gives little to tag."

    summary = f"{first} {second}"
    if len(summary) > 300:
        summary = _truncate_at_word(summary, 300)
    return summary


def _first_relevant_match(text: str, keyword: str) -> re.Match[str] | None:
    """Return the first occurrence that is not negated or contrasted away."""

    pattern = re.compile(
        r"(?<!\w)" + re.escape(keyword) + r"(?!\w)", re.IGNORECASE
    )
    for match in pattern.finditer(text):
        if _is_relevant(text, match):
            return match
    return None


def _is_relevant(text: str, match: re.Match[str]) -> bool:
    """Ignore a keyword preceded by negation or contrasted with 'only want to'."""

    before = text[max(0, match.start() - 45) : match.start()]
    if _NEGATION_RE.search(before):
        return False

    left, right = _sentence_bounds(text, match.start(), match.end())
    only = _ONLY_RE.search(text, left, right)
    if only is not None and match.start() < only.start():
        return False
    return True


def _quote_around(text: str, match: re.Match[str]) -> str:
    """Return the sentence containing the match, or a 200-char exact window."""

    left, right = _sentence_bounds(text, match.start(), match.end())
    quote = text[left:right].strip()

    if len(quote) > 200:
        window_start = max(0, match.start() - 70)
        window_end = min(len(text), window_start + 200)
        if window_end - window_start < 200:
            window_start = max(0, window_end - 200)
        quote = text[window_start:window_end].strip()

    return quote


def _sentence_bounds(text: str, start: int, end: int) -> tuple[int, int]:
    """Find the sentence boundaries around a match, including punctuation."""

    left = max(
        text.rfind(".", 0, start),
        text.rfind("!", 0, start),
        text.rfind("?", 0, start),
        text.rfind("\n", 0, start),
    )
    left = 0 if left == -1 else left + 1

    candidates = [
        position
        for position in (
            text.find(".", end),
            text.find("!", end),
            text.find("?", end),
            text.find("\n", end),
        )
        if position != -1
    ]
    right = min(candidates) + 1 if candidates else len(text)
    return left, right


def _join_words(values: list[str]) -> str:
    """Join a short list with commas and a final 'and'."""

    if len(values) == 1:
        return values[0]
    if len(values) == 2:
        return f"{values[0]} and {values[1]}"
    return ", ".join(values[:-1]) + f" and {values[-1]}"


def _truncate_at_word(text: str, limit: int) -> str:
    """Trim to `limit` characters without cutting a word in half."""

    if len(text) <= limit:
        return text
    cut = text[:limit].rstrip()
    space = cut.rfind(" ")
    if space > limit // 2:
        cut = cut[:space].rstrip()
    return cut
