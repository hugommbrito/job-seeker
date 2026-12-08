# 0033. Screening answers are the person's own; a cover letter is flagged, not refused

2026-11-30. Accepted. Builds "cover letter and screening-answer bank (salary expectation, why
us, availability, work authorisation)" of Phase 3 in the implementation plan, section 7.
Its first point (answers are never generated) is changed by
[ADR 0063](0063-a-forms-other-answers-are-drafted-flagged-and-kept-only-when-saved.md).

## Context

A CV line is short and can be held to its sources strictly: a line that fails a check is never
sent (ADR 0032). A cover letter is prose the person will rewrite to sound like themselves, with
sentences that rest on no bullet at all ("I would like to join…"). Refusing such sentences would
make the feature useless; letting a draft claim what the bank does not would break rule 5 in
spirit.

## Decision

- **Screening answers are kept, never generated.** A per-person list of replies by kind (salary
  expectation, why this company, availability, work authorisation, other) in English or French,
  at most 60. Each application shows them, the posting's language first, to copy.
- **The letter's sources are frozen when it starts**: the bullets the CV would start from (at most
  8), the person's "why this company" answers in the letter's language, their details, the
  company and the role.
- **The model drafts**, citing the bullets each paragraph rests on, through the `writer` alias
  with no tools; the posting's requirements are delimited data.
- **Code flags sentences** (`apps.cv.claims.check_prose`): a number or a name the sources and the
  person's own words lack, a skill no source is tagged with or says, and a verb that claims more
  than the lowest level of the bullets the paragraph cites. After an edit, sentences no longer
  point at bullets, so a verb is held to the highest level among all the letter's bullets.
- **The person decides.** The letter is theirs to edit, and checked again on every save. A PDF is
  made only once nothing is flagged or the person states they have read each flagged sentence
  and stand by it. A failed or missing model leaves an empty letter for the person to write.
- **The PDF** is one page, with the CV's template rules and checks (text layer, font, no image,
  the Canadian format for the header), and is filed with the application as the letter sent.

## Consequences

- A letter can be sent with a flagged sentence, by the person's explicit choice; a CV line
  cannot. That difference is deliberate.
- Two new per-user tables, `cv_answer` and `cv_coverletter`.
