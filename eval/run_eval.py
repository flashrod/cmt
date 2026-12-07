"""Evaluate the drafting step on the labelled sample.

Runs draft_application (the same function used by the pipeline) on every
item in data/labelled_sample.jsonl and writes output/eval.md. Every number
in the report is computed by this script; nothing is hand-typed.

The labelled sample carries experience, project_idea and labels only. The
drafting step receives exactly those two free-text fields plus (empty)
requested areas and rule results, so no label leaks into drafting and no
personal contact data is ever sent to the model.
"""

from __future__ import annotations

import json
import math
import statistics
import sys
import time
from pathlib import Path
from typing import Any

from pipeline import draft_llm
from pipeline.config import EXPORT_DATE
from pipeline.drafting import draft_application
from pipeline.loader import Application

SAMPLE_FILENAME = "labelled_sample.jsonl"
OUTPUT_FILENAME = "eval.md"
DEFAULT_RUNS = 3


def load_samples(path: Path) -> list[dict[str, Any]]:
    """Read labelled_sample.jsonl, skipping blank lines."""

    samples: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8-sig") as handle:
        for line in handle:
            if not line.strip():
                continue
            samples.append(json.loads(line))
    return samples


def build_application(sample: dict[str, Any]) -> Application:
    """Build an Application from one labelled sample.

    The sample only carries experience, project_idea and labels, so the
    remaining fields are empty. None of the personal fields (name, email,
    phone, date of birth, guardian, emergency contact) are populated, so
    nothing that must not reach the model is present even before drafting
    strips it.
    """

    return Application(
        line_number=1,
        application_id=str(sample.get("sample_id", "")),
        data={
            "application_id": str(sample.get("sample_id", "")),
            "channel": "web",
            "applicant": {
                "name": "",
                "email": "",
                "phone": "",
                "date_of_birth": "",
            },
            "guardian": None,
            "requested_areas": [],
            "availability": {"timezone": "", "windows": [], "notes": ""},
            "experience": sample.get("experience", ""),
            "project_idea": sample.get("project_idea", ""),
            "inductions": [],
            "emergency_contact": {
                "name": "",
                "phone": "",
                "relationship": "",
            },
        },
    )


def expected_tags(sample: dict[str, Any]) -> set[str]:
    """Return the expected tag set for a sample."""

    tags = sample.get("expected_tags") or sample.get("tags") or []
    return set(tags)


def expected_needs_review(sample: dict[str, Any]) -> bool:
    """Return the expected needs_review flag for a sample."""

    return bool(sample.get("expected_needs_review"))


def run_once(
    samples: list[dict[str, Any]],
    mode: str,
    config: draft_llm.LLMConfig | None = None,
    fallback_config: draft_llm.LLMConfig | None = None,
) -> tuple[list[dict[str, Any]], list[float]]:
    """Draft every sample once in `mode`.

    Returns (drafts, seconds) where each draft carries sample_id, the draft
    dict and the seconds it took to produce.
    """

    drafts: list[dict[str, Any]] = []
    seconds: list[float] = []
    for sample in samples:
        application = build_application(sample)
        start = time.perf_counter()
        draft = draft_application(
            application, [], mode, config=config,
            fallback_config=fallback_config,
        )
        elapsed = time.perf_counter() - start
        seconds.append(elapsed)
        drafts.append(
            {
                "sample_id": str(sample.get("sample_id", "")),
                "draft": draft,
                "seconds": elapsed,
            }
        )
    return drafts, seconds


def run_mode(
    samples: list[dict[str, Any]], mode: str, runs: int
) -> dict[str, Any]:
    """Run the drafting `runs` times in `mode`.

    Returns a dict with the per-run drafts and timing, plus the aggregate
    seconds across all runs and the LLM retry count (for LLM mode).
    """

    config: draft_llm.LLMConfig | None = None
    fallback_config: draft_llm.LLMConfig | None = None
    if mode == "llm":
        config, fallback_config = draft_llm.load_llm_configs()

    all_runs: list[dict[str, Any]] = []
    all_seconds: list[float] = []
    retries_before = draft_llm.STATS["retries"]
    fallbacks = 0
    for _ in range(runs):
        run_drafts, run_seconds = run_once(
            samples, mode, config, fallback_config
        )
        all_runs.append(run_drafts)
        all_seconds.extend(run_seconds)
        for item in run_drafts:
            draft = item["draft"]
            if (
                mode == "llm"
                and draft.get("drafted_by") == "offline"
                and any(
                    r.startswith("llm_") or r == "drafting_error"
                    for r in draft.get("review_reasons", [])
                )
            ):
                fallbacks += 1
    retries_after = draft_llm.STATS["retries"]

    return {
        "mode": mode,
        "runs": all_runs,
        "seconds": all_seconds,
        "retries": retries_after - retries_before if mode == "llm" else 0,
        "fallbacks": fallbacks,
    }


def percentile(values: list[float], p: float) -> float:
    """Nearest-rank percentile of `values`."""

    if not values:
        return 0.0
    ordered = sorted(values)
    k = math.ceil(p / 100.0 * len(ordered)) - 1
    k = max(0, min(k, len(ordered) - 1))
    return ordered[k]


def speed_summary(seconds: list[float], retries: int) -> dict[str, Any]:
    """Summarise timing: mean, median, p95, min, max, total, retries."""

    return {
        "count": len(seconds),
        "mean": statistics.mean(seconds) if seconds else 0.0,
        "median": statistics.median(seconds) if seconds else 0.0,
        "p95": percentile(seconds, 95),
        "min": min(seconds) if seconds else 0.0,
        "max": max(seconds) if seconds else 0.0,
        "total": sum(seconds),
        "retries": retries,
    }


def drafts_by_sample(run: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Index a run's drafts by sample_id."""

    return {item["sample_id"]: item["draft"] for item in run}


def tag_sets(
    drafts: dict[str, dict[str, Any]],
    samples: list[dict[str, Any]],
) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    """Return (predicted tag sets, expected tag sets) aligned by sample_id."""

    by_id = {str(s.get("sample_id", "")): s for s in samples}
    predicted: dict[str, set[str]] = {}
    expected: dict[str, set[str]] = {}
    for sample_id, draft in drafts.items():
        predicted[sample_id] = set(draft.get("tags", []))
        expected[sample_id] = expected_tags(by_id.get(sample_id, {}))
    return predicted, expected


def micro_prf(
    predicted: dict[str, set[str]], expected: dict[str, set[str]]
) -> dict[str, Any]:
    """Micro-averaged precision, recall, F1 over all tag decisions."""

    tp = fp = fn = 0
    for sample_id, pset in predicted.items():
        eset = expected.get(sample_id, set())
        tp += len(pset & eset)
        fp += len(pset - eset)
        fn += len(eset - pset)
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = (
        2 * precision * recall / (precision + recall)
        if precision + recall
        else 0.0
    )
    return {
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "tp": tp,
        "fp": fp,
        "fn": fn,
    }


def per_tag_metrics(
    predicted: dict[str, set[str]], expected: dict[str, set[str]]
) -> list[dict[str, Any]]:
    """Per-tag precision, recall, F1 and support."""

    all_tags: set[str] = set()
    for pset in predicted.values():
        all_tags |= pset
    for eset in expected.values():
        all_tags |= eset

    rows: list[dict[str, Any]] = []
    for tag in sorted(all_tags):
        tp = fp = fn = 0
        for sample_id, pset in predicted.items():
            in_pred = tag in pset
            in_exp = tag in expected.get(sample_id, set())
            if in_pred and in_exp:
                tp += 1
            elif in_pred and not in_exp:
                fp += 1
            elif not in_pred and in_exp:
                fn += 1
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        f1 = (
            2 * precision * recall / (precision + recall)
            if precision + recall
            else 0.0
        )
        support = sum(1 for eset in expected.values() if tag in eset)
        rows.append(
            {
                "tag": tag,
                "precision": precision,
                "recall": recall,
                "f1": f1,
                "support": support,
                "tp": tp,
                "fp": fp,
                "fn": fn,
            }
        )
    return rows


def exact_set_match_rate(
    predicted: dict[str, set[str]], expected: dict[str, set[str]]
) -> float:
    """Fraction of samples whose predicted tag set equals the expected set."""

    matches = sum(
        1 for sid in predicted if predicted[sid] == expected.get(sid, set())
    )
    return matches / len(predicted) if predicted else 0.0


def jaccard_average(
    predicted: dict[str, set[str]], expected: dict[str, set[str]]
) -> float:
    """Mean Jaccard similarity of predicted vs expected tag sets.

    Jaccard of two empty sets is defined as 1.0; of one empty and one
    non-empty set as 0.0.
    """

    total = 0.0
    for sample_id, pset in predicted.items():
        eset = expected.get(sample_id, set())
        union = pset | eset
        if not union:
            total += 1.0
        else:
            total += len(pset & eset) / len(union)
    return total / len(predicted) if predicted else 0.0


def flag_metrics(
    drafts: dict[str, dict[str, Any]],
    samples: list[dict[str, Any]],
) -> dict[str, Any]:
    """Accuracy, precision, recall, F1 for the needs_review flag.

    Positive = needs_review is True. Includes a 2x2 confusion matrix
    (rows = expected, columns = predicted), the share of drafts flagged,
    and the trivial "always flag" baseline for comparison.
    """

    by_id = {str(s.get("sample_id", "")): s for s in samples}
    tp = fp = tn = fn = 0
    flagged = 0
    actual_positives = 0

    for sample_id, draft in drafts.items():
        predicted_flag = bool(draft.get("needs_review"))
        expected_flag = expected_needs_review(by_id.get(sample_id, {}))
        if predicted_flag:
            flagged += 1
        if expected_flag:
            actual_positives += 1

        if predicted_flag and expected_flag:
            tp += 1
        elif predicted_flag and not expected_flag:
            fp += 1
        elif not predicted_flag and expected_flag:
            fn += 1
        else:
            tn += 1

    total = tp + fp + tn + fn
    accuracy = (tp + tn) / total if total else 0.0
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = (
        2 * precision * recall / (precision + recall)
        if precision + recall
        else 0.0
    )

    # Trivial baseline: always flag.
    baseline_precision = actual_positives / total if total else 0.0
    baseline_recall = 1.0
    baseline_f1 = (
        2 * baseline_precision * baseline_recall
        / (baseline_precision + baseline_recall)
        if baseline_precision + baseline_recall
        else 0.0
    )
    baseline_accuracy = baseline_precision

    return {
        "accuracy": accuracy,
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "tp": tp,
        "fp": fp,
        "tn": tn,
        "fn": fn,
        "flagged": flagged,
        "share_flagged": flagged / total if total else 0.0,
        "total": total,
        "actual_positives": actual_positives,
        "baseline": {
            "precision": baseline_precision,
            "recall": baseline_recall,
            "f1": baseline_f1,
            "accuracy": baseline_accuracy,
        },
    }


def stability(runs: list[list[dict[str, Any]]]) -> dict[str, Any]:
    """Cross-run tag and flag agreement.

    Runs is a list of runs; each run is a list of {sample_id, draft, seconds}.
    Reports average pairwise tag Jaccard, share of apps whose tags changed
    between any pair of runs, and flag agreement.
    """

    if len(runs) < 2:
        return {
            "pairwise_tag_jaccard": 1.0,
            "tags_changed_share": 0.0,
            "flag_agreement": 1.0,
        }

    by_sample_per_run: list[dict[str, dict[str, Any]]] = [
        drafts_by_sample(run) for run in runs
    ]
    sample_ids = list(by_sample_per_run[0].keys())

    jaccards: list[float] = []
    tags_changed = 0
    flag_agree = 0

    for sample_id in sample_ids:
        drafts = [
            by_sample_per_run[r][sample_id]
            for r in range(len(runs))
        ]
        tag_sets_run = [set(d.get("tags", [])) for d in drafts]
        flags = [bool(d.get("needs_review")) for d in drafts]

        # Average pairwise Jaccard across all run pairs for this sample.
        for i in range(len(runs)):
            for j in range(i + 1, len(runs)):
                a = tag_sets_run[i]
                b = tag_sets_run[j]
                union = a | b
                jaccards.append(1.0 if not union else len(a & b) / len(union))

        if len(set(tuple(sorted(s)) for s in tag_sets_run)) > 1:
            tags_changed += 1
        if len(set(flags)) == 1:
            flag_agree += 1

    return {
        "pairwise_tag_jaccard": (
            statistics.mean(jaccards) if jaccards else 1.0
        ),
        "tags_changed_share": tags_changed / len(sample_ids)
        if sample_ids
        else 0.0,
        "flag_agreement": flag_agree / len(sample_ids) if sample_ids else 1.0,
        "runs": len(runs),
    }


def mismatches(
    drafts: dict[str, dict[str, Any]],
    samples: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """List mismatched cases sorted by severity (most severe first).

    Severity = number of tags in symmetric difference + (1 if the
    needs_review flag differs).
    """

    by_id = {str(s.get("sample_id", "")): s for s in samples}
    cases: list[dict[str, Any]] = []

    for sample_id, draft in drafts.items():
        sample = by_id.get(sample_id, {})
        predicted = set(draft.get("tags", []))
        expected = expected_tags(sample)
        missing = sorted(expected - predicted)
        extra = sorted(predicted - expected)
        flag_pred = bool(draft.get("needs_review"))
        flag_exp = expected_needs_review(sample)
        severity = len(missing) + len(extra) + (1 if flag_pred != flag_exp else 0)
        if severity == 0:
            continue

        experience = str(sample.get("experience", ""))
        idea = str(sample.get("project_idea", ""))
        text = (experience + " " + idea).strip()
        excerpt = text[:160] + ("…" if len(text) > 160 else "")

        cases.append(
            {
                "sample_id": sample_id,
                "severity": severity,
                "expected_tags": sorted(expected),
                "predicted_tags": sorted(predicted),
                "missing_tags": missing,
                "extra_tags": extra,
                "expected_flag": flag_exp,
                "predicted_flag": flag_pred,
                "flag_mismatch": flag_pred != flag_exp,
                "excerpt": excerpt,
            }
        )

    cases.sort(key=lambda c: (-c["severity"], c["sample_id"]))
    return cases


def write_eval_md(
    output_dir: Path,
    results: dict[str, Any],
    samples: list[dict[str, Any]],
    run_settings: dict[str, Any],
) -> None:
    """Write the evaluation report to output/eval.md."""

    lines: list[str] = []
    lines.append("# Drafting evaluation")
    lines.append("")
    lines.append(
        f"Generated by `eval/run_eval.py` on {run_settings['date']}. "
        f"Drafting function: `pipeline.drafting.draft_application`. "
        f"Sample size: {run_settings['sample_size']} labelled items. "
        f"Runs per item: {run_settings['runs']}."
    )
    lines.append("")
    lines.append("## Run settings")
    lines.append("")
    lines.append(f"- Mode(s): {run_settings['modes']}")
    lines.append(f"- Runs per item: {run_settings['runs']}")
    lines.append(f"- As-of date: {run_settings['as_of']}")
    lines.append(f"- Sample file: {run_settings['sample_file']}")
    lines.append(f"- Output folder: {run_settings['output_dir']}")
    if run_settings.get("llm_model"):
        lines.append(f"- LLM model: {run_settings['llm_model']}")
    lines.append("")
    lines.append(
        "All numbers below are computed by this script from the labelled "
        "sample and the drafting output. Nothing is hand-typed. The sample "
        "is only 30 items, so percentages are noisy; counts are shown "
        "alongside them."
    )
    lines.append("")

    for mode, result in results.items():
        lines.append(f"## Mode: {mode}")
        lines.append("")
        drafts_by_run = result["runs"]
        last_run = drafts_by_run[-1]
        drafts = drafts_by_sample(last_run)
        seconds = result["seconds"]
        retries = result["retries"]

        predicted, expected = tag_sets(drafts, samples)
        tag_micro = micro_prf(predicted, expected)
        tag_per_tag = per_tag_metrics(predicted, expected)
        exact = exact_set_match_rate(predicted, expected)
        jaccard = jaccard_average(predicted, expected)
        flags = flag_metrics(drafts, samples)
        stab = stability(drafts_by_run)
        speed = speed_summary(seconds, retries)
        errs = mismatches(drafts, samples)

        lines.append("### Tag match")
        lines.append("")
        lines.append(
            "Micro precision, recall and F1 are computed by pooling all "
            "tag decisions across samples: precision = TP / (TP + FP), "
            "recall = TP / (TP + FN), F1 = 2PR / (P + R)."
        )
        lines.append("")
        lines.append(
            f"- Micro precision: {tag_micro['precision']:.3f} "
            f"({tag_micro['tp']} TP / {tag_micro['tp'] + tag_micro['fp']} predicted)"
        )
        lines.append(
            f"- Micro recall: {tag_micro['recall']:.3f} "
            f"({tag_micro['tp']} TP / {tag_micro['tp'] + tag_micro['fn']} expected)"
        )
        lines.append(f"- Micro F1: {tag_micro['f1']:.3f}")
        lines.append(f"- Exact-set-match rate: {exact:.3f}")
        lines.append(f"- Average Jaccard: {jaccard:.3f}")
        lines.append("")
        lines.append("| Tag | Precision | Recall | F1 | Support |")
        lines.append("|-----|-----------|--------|----|---------|")
        for row in tag_per_tag:
            lines.append(
                f"| {row['tag']} | {row['precision']:.3f} | "
                f"{row['recall']:.3f} | {row['f1']:.3f} | {row['support']} |"
            )
        lines.append("")

        lines.append("### Needs-a-person flag")
        lines.append("")
        lines.append(
            "Positive = needs_review is True. The trivial baseline always "
            "flags every application."
        )
        lines.append("")
        lines.append(f"- Accuracy: {flags['accuracy']:.3f}")
        lines.append(f"- Precision: {flags['precision']:.3f}")
        lines.append(f"- Recall: {flags['recall']:.3f}")
        lines.append(f"- F1: {flags['f1']:.3f}")
        lines.append(f"- Share of drafts flagged: {flags['share_flagged']:.3f} "
                     f"({flags['flagged']} / {flags['total']})")
        lines.append("")
        lines.append("### Confusion matrix (rows = expected, cols = predicted)")
        lines.append("")
        lines.append("| | Predicted negative | Predicted positive |")
        lines.append("|---|---|---|")
        lines.append(f"| Expected negative | {flags['tn']} | {flags['fp']} |")
        lines.append(f"| Expected positive | {flags['fn']} | {flags['tp']} |")
        lines.append("")
        lines.append("### Trivial baseline (always flag)")
        lines.append("")
        lines.append(
            f"- Precision: {flags['baseline']['precision']:.3f} "
            f"(= prevalence of flagged items)"
        )
        lines.append(f"- Recall: {flags['baseline']['recall']:.3f}")
        lines.append(f"- F1: {flags['baseline']['f1']:.3f}")
        lines.append(f"- Accuracy: {flags['baseline']['accuracy']:.3f}")
        lines.append("")

        lines.append("### Stability")
        lines.append("")
        lines.append(
            "Tags and the needs_review flag are compared across runs. "
            "Average pairwise tag Jaccard measures tag-set consistency; "
            "tags-changed share is the fraction of applications whose tag "
            "set differs between at least two runs; flag agreement is the "
            "fraction whose needs_review flag is identical in every run."
        )
        lines.append("")
        lines.append(f"- Runs: {stab['runs']}")
        lines.append(f"- Average pairwise tag Jaccard: {stab['pairwise_tag_jaccard']:.3f}")
        lines.append(
            f"- Share of apps whose tags changed between runs: "
            f"{stab['tags_changed_share']:.3f}"
        )
        lines.append(f"- Flag agreement: {stab['flag_agreement']:.3f}")
        lines.append("")

        lines.append("### Speed")
        lines.append("")
        lines.append(
            f"- Mean seconds per draft: {speed['mean']:.3f}"
        )
        lines.append(f"- Median seconds per draft: {speed['median']:.3f}")
        lines.append(f"- p95 seconds per draft: {speed['p95']:.3f}")
        lines.append(f"- Min seconds per draft: {speed['min']:.3f}")
        lines.append(f"- Max seconds per draft: {speed['max']:.3f}")
        lines.append(f"- Total time: {speed['total']:.3f}s")
        if mode == "llm":
            lines.append(f"- LLM retries: {speed['retries']}")
        lines.append("")

        lines.append("### Errors")
        lines.append("")
        lines.append(
            "Cases where the predicted tags or needs_review flag differ from "
            "the labels, sorted by severity (tag differences plus a flag "
            "mismatch). Severity 1 is the least severe."
        )
        lines.append("")
        if not errs:
            lines.append("No mismatches.")
        else:
            lines.append(
                "| Sample | Severity | Expected tags | Predicted tags | Missing | Extra | "
                "Flag exp. | Flag pred. | Excerpt |"
            )
            lines.append(
                "|--------|----------|---------------|----------------|---------|-------|---------|-----------|---------|"
            )
            for case in errs:
                lines.append(
                    f"| {case['sample_id']} | {case['severity']} | "
                    f"{', '.join(case['expected_tags']) or '—'} | "
                    f"{', '.join(case['predicted_tags']) or '—'} | "
                    f"{', '.join(case['missing_tags']) or '—'} | "
                    f"{', '.join(case['extra_tags']) or '—'} | "
                    f"{'yes' if case['expected_flag'] else 'no'} | "
                    f"{'yes' if case['predicted_flag'] else 'no'} | "
                    f"{case['excerpt']} |"
                )
        lines.append("")
        lines.append(
            f"Fallbacks / invalid outputs: {result.get('fallbacks', 0)}"
        )
        lines.append("")

    if len(results) > 1:
        lines.append("## Offline vs LLM comparison")
        lines.append("")
        lines.append("| Metric | Offline | LLM |")
        lines.append("|--------|---------|-----|")
        offline = results.get("offline")
        llm = results.get("llm")
        if offline and llm:
            od = drafts_by_sample(offline["runs"][-1])
            ld = drafts_by_sample(llm["runs"][-1])
            op, oe = tag_sets(od, samples)
            lp, le = tag_sets(ld, samples)
            om = micro_prf(op, oe)
            lm = micro_prf(lp, le)
            oflag = flag_metrics(od, samples)
            lflag = flag_metrics(ld, samples)
            lines.append(
                f"| Micro F1 (tags) | {om['f1']:.3f} | {lm['f1']:.3f} |"
            )
            lines.append(
                f"| Exact-set-match | {exact_set_match_rate(op, oe):.3f} | "
                f"{exact_set_match_rate(lp, le):.3f} |"
            )
            lines.append(
                f"| Flag F1 | {oflag['f1']:.3f} | {lflag['f1']:.3f} |"
            )
            lines.append(
                f"| Share flagged | {oflag['share_flagged']:.3f} | "
                f"{lflag['share_flagged']:.3f} |"
            )
            lines.append(
                f"| Mean s/draft | {speed_summary(offline['seconds'], 0)['mean']:.3f} | "
                f"{speed_summary(llm['seconds'], llm['retries'])['mean']:.3f} |"
            )
            lines.append(
                f"| LLM retries | — | {llm['retries']} |"
            )
        lines.append("")

    lines.append("## Notes")
    lines.append("")
    lines.append(
        "- The drafting function receives only experience, project_idea, "
        "requested areas and rule results. Names, contact details, dates of "
        "birth, guardians, emergency contacts, availability notes and "
        "application ids are never sent to the model."
    )
    lines.append(
        "- No few-shot examples drawn from the labelled sample are used in "
        "the prompt, so no labelled item leaks into drafting."
    )
    lines.append(
        "- The sample is only 30 items, so treat percentages as indicative; "
        "counts are shown alongside them."
    )
    lines.append("")

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / OUTPUT_FILENAME).write_text(
        "\n".join(lines), encoding="utf-8"
    )


def main(argv: list[str] | None = None) -> int:
    """Run the evaluation and write output/eval.md."""

    import argparse

    from datetime import date

    parser = argparse.ArgumentParser(
        prog="python -m eval.run_eval",
        description="Evaluate the drafting step on the labelled sample.",
    )
    parser.add_argument(
        "--input",
        required=True,
        type=Path,
        help="folder containing data/labelled_sample.jsonl",
    )
    parser.add_argument(
        "--output",
        required=True,
        type=Path,
        help="folder where output/eval.md is written",
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help="use the offline drafter; no model calls and no API key needed",
    )
    parser.add_argument(
        "--compare-offline",
        action="store_true",
        help="run both offline and LLM modes and compare them side by side",
    )
    parser.add_argument(
        "--runs",
        type=int,
        default=DEFAULT_RUNS,
        help=f"number of drafting runs per item for stability (default {DEFAULT_RUNS})",
    )
    parser.add_argument(
        "--as-of",
        type=str,
        default=EXPORT_DATE.isoformat(),
        help="reference date (YYYY-MM-DD) for rule logic",
    )

    args = parser.parse_args(argv)

    if args.runs < 1:
        print(
            "error: --runs must be at least 1", file=sys.stderr
        )
        return 2

    samples_path = args.input / SAMPLE_FILENAME
    if not samples_path.exists():
        print(
            f"error: labelled sample not found: {samples_path}",
            file=sys.stderr,
        )
        return 2

    samples = load_samples(samples_path)
    if not samples:
        print(
            "error: labelled sample is empty", file=sys.stderr
        )
        return 2

    modes: list[str] = []
    if args.compare_offline:
        modes = ["offline", "llm"]
    elif args.offline:
        modes = ["offline"]
    else:
        modes = ["llm"]

    # Check LLM settings upfront for any LLM mode, so a missing key fails
    # fast before any drafting happens.
    if "llm" in modes:
        try:
            draft_llm.load_llm_config()
        except draft_llm.LLMConfigError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2

    results: dict[str, Any] = {}
    for mode in modes:
        draft_llm.reset_stats()
        result = run_mode(samples, mode, args.runs)
        results[mode] = result

    run_settings = {
        "date": date.today().isoformat(),
        "sample_size": len(samples),
        "runs": args.runs,
        "modes": ", ".join(modes),
        "as_of": args.as_of,
        "sample_file": str(samples_path),
        "output_dir": str(args.output),
    }
    if "llm" in results:
        try:
            cfg = draft_llm.load_llm_config()
            run_settings["llm_model"] = cfg.model
        except draft_llm.LLMConfigError:
            pass

    write_eval_md(args.output, results, samples, run_settings)

    print(
        f"evaluation written to {args.output / OUTPUT_FILENAME} "
        f"({len(samples)} samples, mode(s): {', '.join(modes)})",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
