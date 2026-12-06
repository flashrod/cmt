# Design notes

Short notes on how this tool works and every rule I had to interpret. Kept to
about two pages; it grows with each stage.

## How it works

Stage 1 reads `data/applications.jsonl` one physical line at a time. Each line
is parsed as JSON and validated. Valid applications are normalised (area ids
lowercased and trimmed, display strings trimmed) but the free text used for
evidence quotes is copied exactly. Invalid lines are written to
`output/rejected.csv` with the physical line number and a reason that starts
with a stable code. Later stages add repeat-applicant handling, rule checks,
drafting and a review app on top of the same loader.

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

## What is sent to the model (Stage 4)

Nothing yet in Stage 1. When drafting is added, the model will receive only the
`experience` and `project_idea` text, requested area ids and names, the code's
rule results, and the allowed tag list. Name, email, phone, date of birth,
stated age, guardian, emergency contact, availability notes and application id
are deliberately excluded: data minimisation for a mostly-minor applicant pool,
none of it helps tagging, and it removes a route for bias or leakage.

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
