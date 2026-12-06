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

### 8. Stage 3: the offline drafter believed negations

The first keyword pass tagged "I don't want to do woodwork at all" as
woodworking and "software is my day job, but here I only want to weld" as
software. The sample contains both traps. Fixed with a small relevance check:
a keyword preceded by a negation is ignored, and a keyword before "only want
to" in the same sentence is ignored. Tests cover both sentences.

### 9. Stage 3: summary cleaning left broken grammar

Removing only the decision verb from "We should approve this applicant" left
"We should this applicant." The validator now drops any sentence containing
decision language and falls back to a factual template if nothing remains.

### 10. Stage 3: a test forgot the requested-area fallback

The empty-text test expected `no_tags_assigned` while requesting ELEC, but the
requested-area fallback correctly supplied the electronics tag. The test was
changed to request an unmapped area. This was a useful reminder that the
fallback is deliberately weaker, not invisible.

### 11. Stage 3: sample score is not a tuning target

A quick check of the offline drafter on the 30-item labelled sample gave 28
exact tag sets and micro F1 0.977. The two misses are "repair old radios"
(expected electronics and metalwork, with no repair tag) and "restore old
wooden furniture" (expected woodworking only). The labels are inconsistent on
the word "repair", and the sample is small. I did not add exceptions for these
two items; the Stage 7 report will show the counts and the noise.

### 12. Stage 4: an inline `__import__("sys")`

When adding optional prompt logging I wrote `__import__("sys").stderr` inside
the function instead of importing `sys` at the top. It worked, but it is
exactly the clever one-liner the brief forbids. Noticed on re-reading the file;
replaced with a normal import.

### 13. Stage 4: an edit deleted a docstring

While inserting the repair-tracking helper, my first edit targeted a line that
also held the next function's docstring, so `_clean_string_list` ended up with
no docstring and a stray blank line. The test run still passed because the code
was valid. Noticed by reading the edited region; the helper was inserted and
the docstring restored.

### 14. Stage 4: a request failure produced the wrong kind of fallback

The first version let `LLMRequestError` escape `build_llm_draft`, so a dead
endpoint produced a bare "drafting failed in code" draft instead of the offline
draft the brief asks for. Writing the 401 test exposed it; both request calls
now return a fallback result with `llm_request_failed`, and the offline drafter
supplies the content.

### 15. Stage 4: an offline-mode delay leaked into model mode

The worker pool paused before every call to be kind to free tiers, but the
pause also ran in offline mode when `--workers 2` was passed. Caught while
reading `_draft_all` after the tests passed; the pause is now limited to model
mode.
