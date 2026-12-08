# 0060. A tailored CV's summary and skills line are proposed with its lines, checked in code and chosen by the person

2026-12-08. Accepted. Adds to [ADR 0032](0032-a-tailored-cv-is-held-to-its-sources-in-code.md),
which kept the header in the person's own words and listed every skill on the bullets shown,
and uses the sentence checks of [ADR 0033](0033-cover-letters-are-flagged-not-refused.md).

## Context

A tailored CV rewrote its lines for the posting, but not the two things a reader takes in first.
The summary at the top was the one the person typed in Settings, the same for every posting.
The skills line was every skill tagged on the bullets shown, the posting's tools first and the
rest alphabetically, up to twenty, so a posting for engineers got the accounting tools of an
older role. Both need the posting's judgment, which is the writer's, and both still have to say
only what the person can stand behind (project rules 4 and 5).

## Decision

- **The same call proposes them** (`cv-rewrite-v2`): besides a line per bullet, the writer
  returns a summary sentence by sentence, each naming the bullets it rests on from any role,
  and a skills line picked from the skills the given bullets are tagged with. It is shown the
  person's own words above the experience (headline, summary, languages). A CV still costs one
  call.
- **Code decides the summary** (`apps.cv.rewriting.check_summary`), sentence by sentence:
  every number, name and skill must be in the bullets the sentence names, in the person's own
  words, or be one of the CV's roles by title and organisation; a sentence that opens with a
  verb claims it for the person, so the verb must be listed for the lowest level among its
  bullets, or, when it names none, be listed for supervised work or be one the person's own
  words use; further in, a strong verb is held as in a letter (`check_prose`). A bullet it was
  not given, a sentence with nothing behind it, and a summary past 800 characters or six
  sentences are problems too. The person's own summary returned as it was always passes; a test
  holds that on the evaluation set, as for lines.
- **The person chooses** the proposal, their own summary or none, as for a line. The database
  refuses "rewrite" while there is a problem, and the PDF waits for the choice. A proposal
  that is the person's summary unchanged needs no choice. Adjusting the CV's header checks the
  proposal again, since a sentence may rest on the person's words: one that no longer passes
  goes back to waiting for a choice.
- **Code keeps the writer's skills** to those tagged on the build's bullets, spelled as tagged,
  in the writer's order, twelve at most. Without a pick (no answer, or nothing on the list),
  code ranks them: the posting's tools in its order, then skills a must-have names, then a
  nice-to-have, then those on lines that answer a must-have, then the rest, the most used
  first, twelve at most. The person removes skills and adds any other tagged on the build's
  bullets, up to twenty. The PDF still prints only skills tagged on a bullet it shows.
- **Nothing is lost without the model** (rule 8): the summary stays the person's and code ranks
  the skills.
- **Builds made before keep their behaviour**: no skills line stored means every skill on the
  bullets shown, as before, and their summary is the person's own.
- **The acceptance check** (`check_cv_build`) checks a chosen summary again from what is stored,
  with the bank bullets it names, and every skill on the line against the bullets shown. The
  writer's evaluation grades the summary with the same check and counts the skills named off
  the list.
- **A saved summary is one paragraph**: line breaks pasted into it are collapsed, as the PDF
  prints it.

## Consequences

- Five columns on `cv_cvbuild`, each with a default of the database's own, and two check
  constraints that every existing row meets. The version still running during the deploy can
  insert builds without them.
- The checks hold names, numbers, skills and verbs; a vague sentence with none of them passes,
  and the person reads it. They do not check the language: a French CV built from an English
  summary is usually refused on its names (acronyms translated), and the person keeps their own
  words, as with lines.
- The writer's instructions changed, so the AI usage page shows earlier CV calls as built from
  other instructions (ADR 0049). A call's content now includes the person's header, so adjusting
  it after the call shows the content as changed since.
- The answer is longer by a few hundred tokens, well inside the writer's output limit.
