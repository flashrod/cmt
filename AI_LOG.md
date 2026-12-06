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

### 5. Stage 2: guardian read from the wrong object

The first version of `_has_named_guardian` looked for `guardian` inside the
`applicant` object. In the data dictionary `guardian` is a top-level field, so
every minor would have failed the guardian rule. Spotted while re-reading the
loader's normalisation before writing the rule tests. Fixed by reading
`application.data["guardian"]` and a test now covers named, absent and blank
guardians.

### 6. Stage 2: daylight saving hidden by datetime subtraction

Python subtracts two aware datetimes that share the same `tzinfo` as wall-clock
values, ignoring the offset change. The DST test for a 01:00-03:00 London window
on 29 March 2026 returned two hours instead of one. Fixed by converting every
materialised interval to UTC before comparing; `window_interval_on` now returns
UTC instants and the test checks a normal week (2 h) against the transition week
(1 h).

### 7. Stage 2: tests that encoded the wrong expectation

Two test failures were my tests, not the code. The "61 minute" case actually
overlapped by 60 because the window ended at 18:00, and the birthday test set
`guardian_below` to 18 while supplying no guardian, so the correct result was
`fail`. Both tests were corrected rather than loosening the rule.
