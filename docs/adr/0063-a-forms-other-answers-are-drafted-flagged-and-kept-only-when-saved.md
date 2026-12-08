# 0063. A form's other answers are drafted in one call, flagged like a letter, and kept only when the person saves them

2026-12-08. Accepted. Answers the drafted topics of
[ADR 0061](0061-a-forms-questions-come-from-a-paste-or-from-the-person.md). Changes the first
point of [ADR 0033](0033-cover-letters-are-flagged-not-refused.md) ("screening answers are kept,
never generated") and uses its sentence checks.

## Context

"Why this company", "how do you use AI", "the most complex system you designed" have no fact
behind them, only the person's experience, written for this employer. ADR 0033 kept such answers
in the person's own words and never generated them, so every form was written from nothing. A
draft helps only if it says no more than the bank does (project rule 5), and the person stays
the one who sends it.

## Decision

- **The person's earlier answers come first.** A question whose words match a kept answer's
  question closely (shared words, at least three quarters) gets that answer as it was written,
  with no call. Answers to similar questions are shown beside each question, to use with one
  click, and are given to the writer as the person's own words.
- **One call per form drafts the rest** (`writer`, prompt `form-answers-v1`, no tools): the
  questions of the two drafted topics that are not entered yet and that the person did not
  write, or those the person asks for again. Its sources are frozen when it starts: up to 60
  bullets of the bank (those the analysis would pick for a CV first), the person's details,
  facts and kept answers, the company and the role, and, when the posting was read, its
  requirements and its text, delimited as untrusted data. The person may add a note ("shorter",
  "mention the migration"), which is part of what is sent.
- **The model returns** for each question its answer, the bullets it rests on, and whether only
  the person can answer it. That last one leaves the answer empty, with a note.
- **Code flags, as for a letter** (`apps.cv.claims.check_prose`), each sentence that says more
  than the bullets it cites, at the lowest level among them: a number or a name that neither the
  bullets nor the person's words hold, a skill no cited bullet shows (a tool the question names
  counts as one), a verb that claims more. The posting's words count as known only in an answer
  about why this company. An answer that is not one of the question's options, or is longer than
  its limit, is flagged too. After the person edits a drafted answer, it is checked against every
  bullet the form was given, at the highest level among them.
- **The person decides.** Copying is always possible: it is their clipboard and their form.
  **Save to my answers** keeps the answer with the person's other answers (ADR 0033), by kind
  from its topic, only once nothing is flagged or the person states they stand by what is.
  Only then is it theirs to reuse. **Entered on the form** freezes an answer with the
  application.
- **Nothing is lost without the model** (rule 8): facts and kept answers are still filled, the
  rest stays empty with the reason, and the person writes it.
- The calls count in the writer's daily limit for what a person asks (ADR 0058) and are listed
  and shown again on the AI usage page (ADR 0049).

## Consequences

- ADR 0033's answer bank now also holds answers that began as a draft, once the person saved
  them. Its other points stand.
- Asking again without changing anything returns the same draft without a new call, as for any
  task (ADR 0008); a note, a changed question or a changed bank makes a new one.
- The checks hold names, numbers, skills and verbs. A vague sentence passes and the person reads
  it, as in a letter.
