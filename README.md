# Brasswork Makerspace: application review pipeline

A take-home project for an AI and Data Science internship. Staff at a fictional
makerspace read applications before booking a safety induction. This repository
validates applications, handles repeat applicants, checks the written rules in
plain Python, and asks a language model to draft a short note for the reviewer.

**The model drafts, a person decides.** Rule results (`pass` / `fail` / `unclear`)
come only from deterministic code. The model never sees a decision and never
sets one.

## Status

This repository is built in stages. **Stage 2 is complete**: validation,
repeat-applicant handling, and the code-only rule checks. Drafting, the review
app and the evaluation script arrive in later stages. The README will be
extended at each stage; the final version is written in Stage 8.

## Prerequisites

- Python 3.11 or newer
- Nothing else for the pipeline and tests. Node.js is only needed if you want to
  rebuild the review UI, and the built UI is committed.

## Clean-machine setup

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Environment variables

Only three variables configure model access. Copy `.env.example` to `.env` and
fill it in. Never commit `.env`.

| Name | Purpose |
|---|---|
| `LLM_BASE_URL` | Base URL of an OpenAI-compatible API, for example `https://api.example.com/v1` |
| `LLM_MODEL` | Model name to request |
| `LLM_API_KEY` | API key for that endpoint |

Offline mode needs no key and makes no network calls.

## Commands

```bash
# Validate lines, keep the latest submission per person, run rule checks
python -m pipeline --input data --output output --offline

# Optional: judge age and induction rules as of a different date
python -m pipeline --input data --output output --offline --as-of 2026-12-01

# Tests
pytest
```

Later stages add the model run, the review app and the evaluation script.

## Where the outputs are

All outputs are written to the `--output` folder (default in the commands above:
`output/`). Stage 2 writes:

| File | Content |
|---|---|
| `output/rejected.csv` | One row per physical line that could not be used, with the 1-based line number and a stable reason code |
| `output/superseded.csv` | Earlier submissions replaced by a later one: `application_id, replaced_by` |
| `output/rule_checks.csv` | Four code-only checks per open area (`area_open`, `age`, `induction`, `availability`), or only `area_open` for a closed/unknown area |
| `output/applications_current.jsonl` | The current validated applications, one JSON object per line, for the review app |

## Notes

- Input data in `data/` is read-only and treated as untrusted text.
- The committed `output/` folder will be produced with a real model in Stage 8;
  the exact model name will be recorded here then.
- Screen recording: added in Stage 8.
