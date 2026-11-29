# 0015. The experience bank's shape, and how a document becomes a proposal for it

2026-11-29. Accepted. Settles how the first item of Phase 2 in the implementation plan,
section 7, is built ("import a CV and a profile export through the model, proposing roles and
bullets with evidence levels; nothing is saved without the user's review"), and the shape of
`experience_roles` and `experience_bullets` in section 4.

## Context

The plan names the tables and the rule, not the details. Five of them had to be decided, and
each one bears on project rule 5, no invented experience.

## Decision

- **Dates keep the precision they were given.** A role's start and end are the text `2021` or
  `2021-03`, checked by a constraint, not a date column. A CV never gives a day and often gives
  no month; a date column would have to invent both.
- **A bullet's tracks are a list of ids on the bullet**, not a link table. An id whose track
  was later removed is ignored wherever the list is read, and ids are never reused. A link
  table would be a per-user table with no column that can hold the isolation suite's canary,
  and the suite asks every per-user table to carry one.
- **The text is taken in code, and only the text goes to the model.** A PDF is read with
  `pypdf` in the worker, bounded in pages and characters; a file with no text layer is reported
  as unreadable and the person pastes the text. The model is then shown exactly what its answer
  is checked against. Sending the PDF itself as a document block was the alternative: it reads
  layout better, but it is a request shape the gateway spike did not cover, and the check would
  still need the text.
- **The model copies; code checks; the person decides.** A bullet is the document's own words.
  Code looks for each bullet in the document, ignoring case, ligatures, spacing and words
  broken across lines. One that is not found is kept and marked, and starts unticked on the
  review screen: dropping it could lose something true, and the person is the judge. A skill
  or a number the document does not contain is dropped, as are dates and a location it does not
  support. The evidence level is read from the wording of the bullet alone, with "unclear" as
  an answer; unclear arrives as no level, and neither the form nor the API accepts a bullet
  without one.
- **The upload is not kept.** Its bytes live in the import's row until the worker has taken the
  text, then are dropped. The text and the proposal stay, because comparing what two documents
  say about one role is Phase 3's consistency audit.

The import is its own entry in `LLM_TASKS`, `bank-import`, on the existing `extractor` alias:
the worker's key needs no change. Its answer copies most of the document back, so it has a
larger output limit and a timeout of its own; a call with its own timeout is made once, and the
task that makes it runs under a longer limit than the worker's default. A test compares the two.

## Consequences

- Sorting and comparing dates is done on text, with a bare year read as generously as it can
  be: `2021` to `2021-03` is accepted.
- A scanned CV cannot be imported; `.docx` is not read either. Both are pasted as text.
- A long profile export can take a few minutes to read. The review page says so and polls.
- Two shapes in the API with the same class name become one entry in the OpenAPI schema, with
  no error. This was found here (`ImportOut`), and a test now fails on it.
