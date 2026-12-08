# 0062. Facts about a person's circumstances are answered in code; self-identification never

2026-12-08. Accepted. Answers the fact topics of
[ADR 0061](0061-a-forms-questions-come-from-a-paste-or-from-the-person.md), and keeps project
rules 3 and 4 for them.

## Context

Many of a form's questions have one true answer that only the person knows: the salary they ask
for in a currency, whether they may work in a country, whether they need sponsorship, where they
live, when they can start. A model asked them would guess, and a guess sent to an employer is
worse than a blank. Some questions are not the app's business at all: gender, race, disability
and veteran status are asked for voluntary self-identification.

## Decision

- **Application facts**: one row per person, JSON checked by Pydantic on every read (rule 3),
  edited under Settings: where they live, whether they would relocate (with a note), when they
  can start, salary figures (currency, per year, month or hour, an amount and an optional upper
  end), and work rights per country (citizen, permanent resident, work permit or none, and
  whether sponsorship is needed). Links, and the location when the facts give none, come from
  the CV details.
- **Code answers a fact question, never the model**:
  - salary: the figure in the currency and period the question names. Amounts are never
    converted; with no figure in that currency, nothing is answered. A question that names no
    currency gets the only currency on file, and says so. A number field gets the amount alone.
  - work authorisation and sponsorship: the country the question names among those on file, or
    the only one on file. Yes or no is put in the question's own option when it has options.
  - location, relocation, start date: the person's words. A yes-or-no question about a start
    date ("can you start within two weeks?") is left to the person, with their words beside it.
  - links: the one on the site the question names (LinkedIn, GitHub), else their other link.
- **What is missing stays empty**, with a note saying what to add and where. When the facts say
  nothing but the person kept an answer of the same kind (ADR 0033), that answer is used as they
  wrote it.
- **"Only you can answer"** (how they heard of the job, a referral, other offers and their
  deadlines, conferences) is never drafted: the answer is empty, with a note.
- **Self-identification is never drafted and never kept.** The database refuses an answer to a
  question of that topic; the question's own words, which are the employer's, are kept.
- **A file question** points to the CV or letter filed with the application.
- Facts are filled when a question is added, when its topic changes and when answers are
  drafted, unless the person has written that answer or marked it as entered on the form.

## Consequences

- One new per-user table, `cv_applicationfacts`.
- A form that asks in a currency the person has no figure in shows the gap rather than a
  conversion: the person decides what to ask for.
- An answer of the person's own is never overwritten by a fact.
