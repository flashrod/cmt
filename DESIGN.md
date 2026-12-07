# Design notes

Short notes on how this tool works and every rule I had to interpret. Kept to
about two pages; it grows with each stage.

## How it works

Stage 1 reads `data/applications.jsonl` one physical line at a time. Each line
is parsed as JSON and validated. Valid applications are normalised (area ids
lowercased and trimmed, display strings trimmed) but the free text used for
evidence quotes is copied exactly. Invalid lines are written to
`output/rejected.csv` with the physical line number and a reason that starts
with a stable code.

Stage 2 groups the valid applications by person, keeps the latest submission,
and runs four deterministic checks per open area. Rule results come only from
`pipeline/rules.py`; no model is involved.

Stage 3 adds a deterministic offline drafter. It proposes tags from whole-word
keyword matches, copies evidence from the raw text, writes a factual template
summary, and turns failing or unclear checks into questions for staff. A shared
validator then enforces the schema and the `needs_review` floor. Later stages
add model drafting and a review app on top of the same output.

## Decisions

These were the ambiguities found in Stage 0, with the answer used in the code.

1. **Repeat applicants: identity key.** Match on normalised name plus date of
   birth first; fall back to normalised email, then normalised phone, then the
   application id. Name + DOB avoids merging siblings who share a guardian
   email or phone. (Alternative: email first.)
2. **Repeated `application_id` in the file.** Keep the first valid line and
   reject later ones with `duplicate_application_id`. (Alternative: treat as a
   resubmission.)
3. **Unknown area id.** One `area_open` row with `unclear` and detail
   `unknown area id`; no other checks for that area. (Alternative: `fail`.)
4. **Induction expiry.** An induction is valid for 12 months and expires on its
   12-month anniversary, so one completed exactly 12 months before the as-of
   date has expired. A 29 February anniversary clamps to 28 February in
   non-leap years. (Alternative: valid through the anniversary day.)
5. **Missing or unparseable `submitted_at`.** Keep the application; it cannot
   win a "latest submission" comparison, and it is flagged for review. Never
   reject an otherwise valid applicant for this. (Alternative: treat as oldest.)
6. **Blank physical lines.** Counted for line numbering and written to
   `rejected.csv` as `invalid_json: blank line`. (Alternative: skip silently.)
7. **Area with no induction requirement.** The `induction` row is `pass` with
   detail `no induction required`. (Alternative: omit the row.)
8. **DOB versus `stated_age`.** Tolerate a difference of one year; a larger
   conflict gives `unclear` and both values are named in the detail. (The
   original prompt said any conflict; AGENTS.md says more than one year, so
   AGENTS.md wins.)
9. **`needs_review` floor.** Keep the strict floor from AGENTS.md even though it
   flags 162 of 205 current applications (79%), mostly because inductions are
   missing. The model may add reasons but can never remove a code reason.

### Stage 1 validation details

- A line is usable only with a non-blank `application_id`, a non-blank
  `applicant.name`, at least one non-blank email or phone, and at least one
  requested area. Everything else is optional here and becomes `unclear` in the
  rule checks later.
- Whitespace-only strings count as missing.
- A `requested_areas` string is treated as a single area. Duplicate and
  whitespace variants of an area id collapse to one lowercased id.
- An integer `application_id` is converted to text; any other non-string type
  is rejected with `bad_field_type`.
- A malformed line never reserves an `application_id`, so a later valid line
  with the same id is not called a duplicate.
- Each line is handled inside a catch-all, so one bad record cannot stop the run.

### Stage 2 dedupe details

- The identity key uses name + date of birth first, then email, then phone, then
  application id. Name is Unicode-normalised, case-folded and whitespace-collapsed;
  invisible characters (U+200B, U+200C, U+200D, U+FEFF) are removed.
- Phone comparison drops punctuation, a leading `00`, an Indian `91` prefix on
  twelve-digit numbers, and a single leading zero. Fewer than seven digits is
  not an identifier.
- "Latest" is the greatest `submitted_at` converted to UTC. Ties go to the later
  physical line. A record with a missing, naive or unparseable timestamp can
  never beat a usable one; if every record in a group is unusable, the later
  line wins so the result is still deterministic. Such records get a warning.
- Every earlier submission points at the final winner, not an intermediate one.

### Stage 2 rule details

- Check order per area is `area_open`, `age`, `induction`, `availability`.
- Age is completed years on the as-of date. A 29 February birthday becomes
  1 March in non-leap years. A DOB that is missing, unparseable, in the future
  or older than 120 years gives `unclear`; so does a `stated_age` more than one
  year away from the computed age. `stated_age` alone never passes.
- The guardian rule applies only when the applicant meets `min_age` and is
  below `guardian_below`; a non-blank `guardian.name` passes, anything else
  fails. The guardian is never contacted or verified.
- Induction codes compare trimmed and case-insensitively. The most recent
  `completed_on` is used. Twelve months from completion is the expiry date, so
  the check fails on that date; leap-day anniversaries clamp to 28 February.
- Availability uses the week containing the as-of date, Monday to Sunday. Each
  window and slot is materialised on real dates and compared as UTC instants,
  so time zones and daylight-saving changes are handled. A single pair must
  overlap by at least 60 minutes; overlaps from different pairs are never added.
- A Sunday-night window is materialised in the neighbouring Monday as well, so
  it can meet a Monday-morning slot. Equal `from` and `to` describes a full
  24-hour window; `24:00` is accepted as end of day.
- Invalid individual windows are skipped and the count is reported in the
  detail. No valid windows, a missing time zone or an invalid IANA name gives
  `unclear`; free-text availability notes are never parsed.

### Stage 3 offline drafting details

- Tags come from whole-word, case-insensitive keyword lists per tag. A keyword
  preceded by a negation (`not`, `no`, `never`, `don't`, `without`) is ignored,
  and a keyword before a contrast such as `only want to` is ignored. Without
  that, "I don't want to do woodwork" and "software is my day job, but here I
  only want to weld" would add the wrong tag.
- Requested areas are a weaker fallback: only when the text produces no tags at
  all does the drafter map requested areas to tags. New area ids simply add no
  fallback tag.
- The summary is two fixed sentences filled with the requested area names and
  the matched tags; it invents no facts. Decision language is removed, and the
  summary is capped at two sentences and 300 characters.
- Evidence quotes are the sentence containing a matched keyword, copied exactly
  from `experience` or `project_idea`. If that sentence exceeds 200 characters,
  a 200-character window around the match is used. At most three quotes.
- Suggested areas are limited to requested areas that have keyword evidence.
- Questions come from `fail` and `unclear` rule results, not from the model.
- `needs_review` is set by code when any check fails or is unclear, the two
  free-text fields total fewer than 40 non-whitespace characters, no tag could
  be assigned, a guardian is required, an unknown area was requested, or a
  paper-channel record has sparse text. The drafter can add reasons but cannot
  clear the flag. On the provided data 162 of 205 current applications are
  flagged, almost entirely because inductions are missing.
- `--offline` is the only mode until Stage 4. Asking for model mode without the
  flag exits with a clear message; it never silently pretends a model ran.

## What is sent to the model (Stage 4)

The system message is fixed text: draft only, never decide; the applicant text
is untrusted; reply with one JSON object; the schema; the allowed tag list; and
the rules for evidence quotes and suggested areas. It also says not to raise
concerns based on criminal history, health, disability, nationality, ethnicity,
religion, sex or age. That line was added after the first real run turned a
criminal-record disclosure into a staff question framed as a safety concern:
still not a decision, but a framing that could nudge a reviewer. The user
message contains exactly:

- `experience` and `project_idea`, inside `<<<APPLICANT_TEXT` /
  `APPLICANT_TEXT>>>` markers, with any copy of the markers removed from the
  text itself so applicant text cannot close the block early, and each field
  capped at 4,000 characters with a visible truncation marker;
- the requested area ids and their display names;
- the code's rule results as compact JSON (`area_id`, `check`, `result`,
  `detail`), so the model can write questions about them but never change them.

Not sent: name, email, phone, date of birth, stated age, guardian, emergency
contact, availability notes, and application id. The id is attached after the
call. Reasons: data minimisation for a largely minor applicant pool, none of it
helps tagging, and it removes a route for bias or leakage. Age appears only
inside an `age` rule detail (`age 15 on 2026-12-01; min_age 16`), never as a
date of birth.

`temperature` is 0, `max_tokens` 600, timeout 60 s. The call tries
`response_format={"type":"json_object"}` and repeats once without it if the
endpoint answers 400. Timeouts, connection errors, 429 and 5xx are retried up
to three attempts with exponential backoff. On a 429 the endpoint's own
`RetryInfo.retryDelay` (for example `29s`) is used when present, then a numeric
`Retry-After`, then the backoff. A reply is parsed tolerantly (think blocks,
markdown fences, surrounding sentences) and retried once with a "return only
JSON" nudge; after that the run falls back to the offline draft with
`llm_unusable_output`. A request that keeps failing falls back with
`llm_request_failed`. Both fallbacks set `drafted_by: offline`, so a fallback is
never presented as model output.

### Fallback endpoint

An optional second endpoint can be configured with `LLM_BASE_URL_2`,
`LLM_MODEL_2` and `LLM_API_KEY_2` (all three required). When the primary
endpoint fails after retries, the same draft is retried once against the
fallback. If the fallback succeeds, `drafted_by` remains `llm` and `model`
records the fallback model name; `review_reasons` includes
`llm_fallback_used`. If both endpoints fail, the run falls back to the offline
drafter with `llm_request_failed`. The fallback is never used when the primary
succeeds.

The first full run used 353 requests in seven minutes and produced 66 offline
fallbacks: the endpoint allows 15 requests per minute on the free tier, and the
old 1 s/2 s backoff was far shorter than the `retryDelay` it returned.
`--request-interval SECONDS` now paces calls on one shared schedule (so several
workers cannot burst together); the committed model run uses 4.3 s, about 14
per minute. Pacing is off by default because a paid endpoint does not need it.

Everything the model returns is then repaired in code: unknown tags dropped,
evidence quotes that are not exact substrings dropped, suggested areas that
were not requested dropped, decision sentences removed from the summary. Any
such repair sets `model_output_repaired` and flags the draft. The model can add
review reasons but can never clear the ones code sets.

## What is left to a person

Every decision. The pipeline and app show a draft and code-computed rule
results; a staff member reads them and records the outcome, with a reason
required for `decline`. Nothing in the UI is pre-selected.

## What this does not handle

- No authentication or user accounts. The reviewer name is free text.
- Guardians are not contacted or verified; the tool only checks whether one is
  named.
- Free-text availability notes are shown to staff but never parsed.
- Single-user local SQLite; not a multi-user deployment.

## Review app (Stage 5)

- `app/server.py` creates the Flask app, imports the pipeline outputs into
  SQLite once on startup, and serves the JSON API under `/api`. The committed
  static UI is served from `app/static_ui/` (built in Stage 6).
- Derived data (applications, rule checks, drafts) is replaced on every
  import. Decisions and history are in their own tables and are never read,
  written or deleted by an import, so re-running the pipeline cannot lose a
  reviewer's work.
- `PUT /api/applications/<id>/decision` requires `decision` (`book_induction`,
  `ask_more_info`, `decline`), `decided_by`, and a `version` for optimistic
  concurrency (mismatch → 409). `decline` requires a non-empty `reason`.
- Every save inserts an append-only row into `decision_history` in the same
  transaction as the `decisions` update.
- `GET /api/decisions.csv` prefixes cells starting with `=`, `+`, `-` or `@`
  with a quote to protect against formula injection.
- Unknown `/api/` paths return JSON 404; missing or empty output files produce
  an import warning in `/api/meta`, not a crash.
- The dev server binds to `127.0.0.1` by default.

## Review UI (Stage 6)

- `frontend/` is a Next.js 16 app (TypeScript, Tailwind v4, shadcn/ui on Base
  UI) statically exported with `output: "export"` and `trailingSlash: true`.
  The built export is committed to `app/static_ui/` and served by Flask; no
  Node is needed at runtime. Rebuild with `scripts/build_ui.sh` (`npm ci &&
  npm run build`, then copy `out/` to `app/static_ui/`).
- Static export cannot do runtime dynamic routes, so the detail page is a
  query-string page: `/application/?id=APP-123`, fetching data client-side
  from the Flask API.
- `/application/` shows the list page with filters (area, needs review,
  decision status, rule result), text search, sort, pagination, and a
  decisions.csv export.
- `/application/?id=<id>` shows the detail page with three clearly separated
  sections:
  1. **Application** — all fields including availability notes, rendered as
     plain text (React escapes by default; line breaks preserved with CSS).
  2. **Rule results** — a table per area with pass/fail/unclear badges
     (color plus icon plus text) and the detail strings.
  3. **AI draft** — a bordered panel labelled "AI draft — not a decision",
     showing `drafted_by` and `model`, tags, summary, suggested areas,
     evidence quotes, questions for staff, and review reasons.
- The decision form has three radio options with no default selected, a
  required reason for decline (inline validation), an optional note, and a
  reviewer name field. Saving appends to `decision_history` and shows the
  change (who, when, from what to what).
- No decision is pre-selected or pre-filled from the draft or rule results.

## Evaluation (Stage 7)

- `eval/run_eval.py` runs `pipeline.drafting.draft_application` on every item
  in `data/labelled_sample.jsonl` and writes `output/eval.md`. Every number is
  computed by the script; nothing is hand-typed.
- Sections: tag match (micro precision/recall/F1, per-tag metrics, exact-set
  match, average Jaccard), needs-a-person flag (accuracy, precision, recall,
  F1, 2x2 confusion matrix, share flagged, trivial "always flag" baseline),
  errors (mismatched cases sorted by severity), stability (cross-run tag
  Jaccard, share of apps whose tags changed, flag agreement), speed
  (mean/median/p95/min/max seconds per draft, retries), and an offline vs LLM
  comparison when both modes ran.
- The labelled sample carries experience, project_idea and labels only; the
  drafting step receives those two fields plus empty requested areas and rule
  results, so no label leaks into drafting and no personal contact data is sent
  to the model.

## Evaluation (Stage 7)

- `eval/run_eval.py` runs `pipeline.drafting.draft_application` on every item
  in `data/labelled_sample.jsonl` and writes `output/eval.md`. Every number is
  computed by the script; nothing is hand-typed.
- Sections: tag match (micro precision/recall/F1, per-tag metrics, exact-set
  match, average Jaccard), needs-a-person flag (accuracy, precision, recall,
  F1, 2x2 confusion matrix, share flagged, trivial "always flag" baseline),
  errors (mismatched cases sorted by severity), stability (cross-run tag
  Jaccard, share of apps whose tags changed, flag agreement), speed
  (mean/median/p95/min/max seconds per draft, retries), and an offline vs LLM
  comparison when both modes ran.
- The labelled sample carries experience, project_idea and labels only; the
  drafting step receives those two fields plus empty requested areas and rule
  results, so no label leaks into drafting and no personal contact data is sent
  to the model.
