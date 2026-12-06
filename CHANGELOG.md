# Changelog

All notable changes to this project. Format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
stage tags rather than strict semantic versions.

## [Unreleased]

### Added

- Repository skeleton: `.gitignore`, `.env.example`, `requirements.txt`,
  `pytest.ini`, package folders `pipeline/` and `tests/`.
- `pipeline/config.py` with `EXPORT_DATE` (2026-12-01), allowed tags and
  rejection codes.
- `pipeline/loader.py`: line-by-line JSON parsing and validation, stable
  rejection codes, normalisation of area ids and display strings, exact
  preservation of evidence text, duplicate `application_id` handling.
- `pipeline/writer.py`: atomic UTF-8 CSV and JSON Lines writers (temporary file
  then replace).
- `pipeline/__main__.py`: `--input`, `--output`, `--offline`, `--as-of`.
- `pipeline/timeutil.py`: ISO timestamp/date/day/time parsing, guardianship-free
  date arithmetic, weekly window materialisation, time-zone and DST-aware
  overlap maths.
- `pipeline/dedupe.py`: identity keys (name + DOB, then email, phone, id),
  latest-submission selection in UTC, superseded rows.
- `pipeline/rules.py`: `areas.json` loading, and the `area_open`, `age`,
  `induction` and `availability` checks with stable pass/fail/unclear results.
- Output files: `rejected.csv`, `superseded.csv`, `rule_checks.csv`,
  `applications_current.jsonl`.
- Tests for the loader, writer, time helpers, dedupe, rules and CLI.

### Notes

- `data/` is unchanged; it is read-only input.
- Stage 2 run on the provided data: 210 lines read, 4 rejected, 1 superseded,
  205 current applications, 962 rule rows.
