# Changelog

All notable changes to this project. Format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
stage tags rather than strict semantic versions.

## [Unreleased]

### Added (Stage 4: model drafting)

- `pipeline/draft_llm.py`: prompt building, an OpenAI-compatible
  `/chat/completions` client, tolerant JSON parsing, retries with exponential
  backoff and `Retry-After`, and a one-shot fallback when the endpoint rejects
  `response_format`.
- `pipeline/drafting.py`: the `llm` mode, with an offline fallback that keeps
  `drafted_by: offline` and records `llm_unusable_output` or
  `llm_request_failed`.
- `pipeline/draft_validate.py`: `model_output_repaired` reason whenever code
  had to change a model draft.
- CLI: model mode, `--workers` (1 to 8, default 1), `--request-interval` and
  `--verbose`; model settings are checked before any input is read; progress
  and retries are logged to stderr.
- A fairness line in the system prompt: the model must not raise concerns based
  on criminal history, health, disability, nationality, ethnicity, religion,
  sex or age.
- `RetryInfo.retryDelay` from a 429 response body is honoured, so a free-tier
  rate limit is waited out rather than exhausted.
- Each free-text field is capped at 4,000 characters in the prompt, after a
  50,000-character spam field made the model return truncated JSON.
- Optional fallback endpoint (`LLM_BASE_URL_2`, `LLM_MODEL_2`,
  `LLM_API_KEY_2`): when the primary endpoint is rate-limited or unreachable,
  the same draft is retried once against the fallback before falling back to
  the offline drafter.
- Tests for the model client with a fake endpoint: fences, think blocks,
  surrounding text, invalid JSON, 429 with `Retry-After`, timeouts, 400 on
  `response_format`, 401, injected delimiters, invalid tags, fake quotes, and
  the rule floor.

### Changed (Stage 4)

- `tests/conftest.py` keeps the suite away from any real `.env` or API key.
- The CLI no longer requires `--offline`; it requires the three `LLM_*`
  variables when `--offline` is absent.

### Added (Stage 5: review backend)

- `app/db.py`: SQLite schema with derived tables (`applications`, `rule_checks`,
  `drafts`) and staff tables (`decisions`, `decision_history`); imports never
  touch decisions, and history is append-only.
- `app/importer.py`: replaces derived tables from pipeline outputs, skipping
  unusable lines with warnings instead of crashing.
- `app/api.py`: JSON API under `/api` — `meta`, `areas`, `applications`
  (list with filters/search/sort/pagination), `applications/<id>` detail,
  `applications/<id>/decision` (PUT with version conflict → 409, decline
  requires a reason), and `decisions.csv` with formula-injection protection.
- `app/server.py` and `app/__main__.py`: `python -m app --input --output
  --db --port`, importing on startup and binding to 127.0.0.1.
- `tests/test_api.py`: 16 tests for the importer and all API endpoints.

### Added (Stage 6: review UI)

- `frontend/`: Next.js 16 + Tailwind v4 + shadcn/ui, statically exported with
  `output: "export"` and `trailingSlash: true`
- `app/static_ui/`: committed static export, served by Flask; no Node needed at
  runtime
- `scripts/build_ui.sh`: rebuild script (`npm ci && npm run build`, then copy
  `out/` to `app/static_ui/`)
- `app/server.py`: serves static UI at `/`, `/application/`, and
  `/application/<path>`; JSON 404 for unknown `/api/` paths
- List page: table with filters (area, status, result), search, sort,
  pagination, decisions.csv export
- Detail page: application, rule results, and AI draft sections plus the
  decision form (no pre-selected decision; decline requires a reason)

### Added (Stage 7: evaluation)

- `eval/run_eval.py`: runs `draft_application` on `labelled_sample.jsonl` and
  writes `output/eval.md` — tag metrics, needs-a-person flag with confusion
  matrix, mismatch table, stability, speed, offline vs LLM comparison.
- `eval/__init__.py`: package marker.

### Changed (all stages)

- README, DESIGN, CHANGELOG, AI_LOG updated for each stage.
- `output/` committed from a real model run (`gemini-2.5-flash`): 204 of 205
  drafts by the model, one offline fallback.

## [v1.0] - 2026-12-06

Final release: all stages complete (validation, dedupe, rule checks, offline
and model drafting, review backend, review UI, evaluation).

### Added

- `output/drafts.jsonl`, `output/rule_checks.csv`, `output/rejected.csv`,
  `output/superseded.csv`, `output/applications_current.jsonl` committed from
  the model run.
- `output/eval.md` committed from the offline evaluation run.
- Annotated tag `v1.0`.

## [v0.1] - 2026-12-06

First working release: validation, repeat-applicant handling, code-only rule
checks and the deterministic offline drafter, all in one command.

### Added

- Repository skeleton: `.gitignore`, `.env.example`, `requirements.txt`,
  `pytest.ini`, package folders `pipeline/` and `tests/`.
- `pipeline/config.py` with `EXPORT_DATE` (2026-12-01), allowed tags, rejection
  codes and output filenames.
- `pipeline/loader.py`: line-by-line JSON parsing and validation, stable
  rejection codes, normalisation of area ids and display strings, exact
  preservation of evidence text, duplicate `application_id` handling.
- `pipeline/writer.py`: atomic UTF-8 CSV and JSON Lines writers (temporary file
  then replace).
- `pipeline/timeutil.py`: ISO timestamp/date/day/time parsing, age arithmetic,
  weekly window materialisation, time-zone and DST-aware overlap maths.
- `pipeline/dedupe.py`: identity keys (name + DOB, then email, phone, id),
  latest-submission selection in UTC, superseded rows.
- `pipeline/rules.py`: `areas.json` loading and the `area_open`, `age`,
  `induction` and `availability` checks with pass/fail/unclear results.
- `pipeline/draft_offline.py`: keyword tags, exact evidence quotes, factual
  summaries and staff questions from rule results.
- `pipeline/draft_validate.py`: schema repair, allowed tags, evidence substring
  checks, decision-language removal and the `needs_review` floor.
- `pipeline/drafting.py`: `draft_application` entry point, offline dispatch and
  a safe error draft.
- `pipeline/__main__.py`: `--input`, `--output`, `--offline`, `--as-of`; writes
  `rejected.csv`, `superseded.csv`, `rule_checks.csv`,
  `applications_current.jsonl` and `drafts.jsonl`.
- Tests for the loader, writer, time helpers, dedupe, rules, offline drafter,
  draft validator and CLI.

### Notes

- `data/` is unchanged; it is read-only input.
- Run on the provided data: 210 lines read, 4 rejected, 1 superseded, 205
  current applications, 962 rule rows, 205 offline drafts, 162 flagged for
  review.
