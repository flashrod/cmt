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
- `pipeline/writer.py`: atomic UTF-8 CSV writer (temporary file then replace).
- `pipeline/__main__.py`: `--input`, `--output`, `--offline`, `--as-of`;
  writes `output/rejected.csv`.
- Tests for the loader, the writer and the CLI.

### Notes

- `data/` is unchanged; it is read-only input.
