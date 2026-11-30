# 0030. The consistency audit compares the bank with every document read into it

2026-11-30. Accepted. Builds the first item of Phase 3 in the implementation plan, section 7:
"consistency audit between a user's profile sources (dates, titles), shown as a checklist".

## Context

A person's CV, their public profile and what they keep in the bank drift apart: a start month
corrected in one place and not another, a title shortened on the CV. A recruiter who reads two of
them notices. The bank import of Phase 2 (ADR 0015) keeps each document's reading for this
reason. What had to be decided is what counts as the same role, what counts as a difference, and
what the checklist remembers.

## Decision

- **The sources** are the bank and every document whose reading produced a proposal, saved or
  not, in the order they were read. A document the person discards stops being a source.
- **The same role** is found within one organisation, compared by the normalised name the
  sources already use for companies (legal form, case and punctuation ignored), with degrees kept
  apart from jobs. A role joins the most alike group that has nothing yet from its own source, if
  it is alike enough: 0.6 for how many title words the two share, 0.4 for overlapping dates.
  Roles without an organisation are not compared.
- **A difference** is a title that differs once case, punctuation and spacing are ignored, or a
  date that cannot be the same date: a different year, or a different month where both give one.
  "2021" against "2021-03" is the same date told less precisely. "Current" against an end date
  differs. A source that gives no date says nothing.
- **Worked out every time, not stored.** A difference fixed at its source disappears. The person
  can tick one off as seen; the tick is kept by a key that hashes the field, the organisation and
  every source's value, so it never hides a new difference. A tick can only be given to a
  difference that is there.
- No model is asked anything. The headline is not compared: the reading of a document does not
  take it, and taking it needs a new prompt version and a new reading.

## Consequences

- An older CV kept beside a newer one shows every change between them as a difference until it
  is discarded.
- Two roles at one organisation with different titles and dates that overlap may be taken for one
  role and shown as a title difference; ticking it off is the way out.
- One new per-user table, `experience_auditmark`.
