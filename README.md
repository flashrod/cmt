# Brasswork Makerspace: application review pipeline

A take-home project for an AI and Data Science internship. Staff at a fictional
makerspace read applications before booking a safety induction. This repository
validates applications, handles repeat applicants, checks the written rules in
plain Python, and asks a language model to draft a short note for the reviewer.

**The model drafts, a person decides.** Rule results (`pass` / `fail` / `unclear`)
come only from deterministic code. The model never sees a decision and never
sets one.

## Status

This repository is built in stages. **All stages complete** and tagged
`v1.0`: validation, repeat-applicant handling, rule checks, the deterministic
offline drafter, the model drafter, the review backend (Flask + SQLite + JSON
API), the review UI (Next.js static export committed to `app/static_ui/`), and
the evaluation script writing `output/eval.md`.

The committed `output/` is from a real model run (`gemini-2.5-flash` through
Google's OpenAI-compatible endpoint): 204 of 205 drafts by the model, one
offline fallback. Offline mode still reproduces its own output byte for byte.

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

### Optional fallback endpoint

| Name | Purpose |
|---|---|
| `LLM_BASE_URL_2` | Base URL of a second OpenAI-compatible API (for example Groq) |
| `LLM_MODEL_2` | Model name to request from the fallback |
| `LLM_API_KEY_2` | API key for the fallback endpoint |

All three must be set together; if any are missing, no fallback is configured.
When the primary endpoint is rate-limited or unreachable, the pipeline
automatically retries on the fallback before falling back to the offline
drafter.

Offline mode needs no key and makes no network calls.

## Commands

```bash
# Offline: validate, dedupe, run rule checks, draft from keywords
python -m pipeline --input data --output output --offline

# Model: same pipeline, one model call per current application
python -m pipeline --input data --output output

# Optional flags
python -m pipeline --input data --output output --as-of 2026-12-01
python -m pipeline --input data --output output --workers 2
python -m pipeline --input data --output output --request-interval 4.3
python -m pipeline --input data --output output --verbose   # logs full prompts

# Tests
pytest
```

# Evaluate the drafting step

```bash
python -m eval.run_eval --input data --output output --offline
```

Writes `output/eval.md`. Without `--offline` it uses the model (needs the
three `LLM_*` variables).

# Rebuild the static UI (requires Node)

```
cd frontend && npm ci && npm run build
cp -r out/. ../app/static_ui/
```

Or use the provided script:

```
./scripts/build_ui.sh
```

# Start the review app (JSON API + committed static UI; no Node needed)

```
python -m app --input data --output output --db decisions.db --port 5000
```

Then open `http://127.0.0.1:5000/application/` in your browser.

Without `--offline` the CLI checks the three `LLM_*` variables first and exits
with a clear message if any are missing. Every unusable model reply falls back
to the offline draft and is flagged for review, so a run always finishes. A
model-mode run logs `retries` in its summary line. `--workers` defaults to 1 to
stay friendly to free-tier rate limits; `--request-interval` adds a minimum
spacing between calls on one shared schedule (about 4.3 seconds keeps a
15-requests-per-minute free tier under its limit). The review app and
evaluation script are included in this release.

## Where the outputs are

All outputs are written to the `--output` folder (default in the commands above:
`output/`). The pipeline always writes all five:

| File | Content |
|---|---|
| `output/rejected.csv` | One row per physical line that could not be used, with the 1-based line number and a stable reason code |
| `output/superseded.csv` | Earlier submissions replaced by a later one: `application_id, replaced_by` |
| `output/rule_checks.csv` | Four code-only checks per open area (`area_open`, `age`, `induction`, `availability`), or only `area_open` for a closed/unknown area |
| `output/applications_current.jsonl` | The current validated applications, one JSON object per line, for the review app |
| `output/drafts.jsonl` | One draft per current application, from the model or the offline drafter |

## Notes

- Input data in `data/` is read-only and treated as untrusted text.
- The committed `output/` comes from a real model run on 6 December 2026 with
  `gemini-2.5-flash` through Google's OpenAI-compatible endpoint: 204 of 205
  drafts by the model, one offline fallback (a 50,000-character spam field,
  fixed by the 4,000-character cap). `output/eval.md` is generated by
  `eval/run_eval.py` in offline mode.
- Screen recording: not yet available (added when the reviewer walks through
  the app). The one-command start command above lets you reproduce it locally.
