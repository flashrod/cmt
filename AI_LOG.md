# AI log

A running record of what the AI assistant did, where it was wrong, and what I
changed. Newest at the bottom.

## Tools used

- An AI coding assistant (OpenCode with DeepSeek) wrote the first draft of the
  code, tests and notes from the specification in `AGENTS.md`.

## Mistakes and corrections

### 1. Stage 0: guessed before reading the data

The assistant's first pass assumed every application had a complete `applicant`
object and well-formed `submitted_at`. Reading the file showed a truncated JSON
line 156, a shared guardian email used by two siblings, and a zero-width space
inside one email address. Nothing was coded on the assumption; the Stage 0
report records the real shapes and the loader tests cover them.

### 2. Stage 0: case-sensitive area ids

The first sketch of the loader compared area ids exactly. The data contains area
ids with different case and padding. Fixed by normalising to lowercase and
trimmed in `_extract_areas`, and a test now asserts `["ELEC", "elec", "  ELEC  "]`
collapses to `["elec"]`.

### 3. Stage 1: escaped characters in test data

The first version of the loader tests called `json.dumps` with default settings,
which escapes Hindi text and emoji. The test then compared against the escaped
form rather than the real text. Spotted by reading the test output byte by byte.
Fixed with `ensure_ascii=False` and a separate Unicode preservation test.

### 4. Stage 1: trimming evidence text

An early idea was to trim `experience` and `project_idea` on load. That would
have broken the later rule that every evidence quote is an exact substring of
the raw field. The loader now trims display fields only and copies the free text
unchanged; `test_valid_application_loads_and_preserves_raw_text` guards it.
