# 0022. Judging and the score: what the model is asked, what code checks, and how the number is made

2026-11-29. Accepted. Builds stage 3 of the implementation plan, section 5.1, with the
extraction of 5.2, the verdicts of 5.3 and the components of 5.4, and settles the details those
sections leave to the implementation.

## Context

The plan fixes the shape: a shared extraction, a per-user verdict, a score computed in code
from profile weights, and `rank_stored` to recompute it. It leaves open how a failure is
treated, what each component's formula is, and what "reproducible" has to mean for a score that
depends on a posting's age.

## Decision

- **The extraction is shared and holds only what the posting says.** It is stored once per
  posting and prompt version with the hash of the text it read. Its call is recorded for the
  person whose ranking needed it first; the next person pays for nothing. Every stated value
  must come with words that are in the posting, or it is dropped and named under "issues".
  Requirements are numbered by code, not by the model.
- **Each requirement says whether it asks for doing the work oneself.** That is what the
  evidence rule needs: a requirement marked hands-on is met only by a bullet at evidence level
  `hands_on`. Where the model says "met" on led or supervised evidence, code makes it
  "partial" and flags it.
- **A verdict is held to the posting and to the evidence.** A quote that is not in the posting,
  or a cited bullet that was not in the evidence given, turns that verdict into "unknown". So
  does "met" with no bullet cited. A requirement the model skipped is "unknown".
- **The judging call starts with the rubric and the person's evidence for the track**, which is
  the same for every posting judged for that person and track, and is what the prompt cache
  holds. The posting and its requirements follow.
- **The pool and the allowance.** Open postings that passed the filters and have no verdict at
  the current prompt version, closest to a track first, as many a day as the profile says. The
  filters run again once the posting has been read, and a posting ruled out then costs no
  verdict. An aggregator's snippet is never judged.
- **Two kinds of failure.** A refusal, an unusable answer or a cut-off answer is recorded and
  not asked again at this prompt version: asking again would pay again for the same result. A
  missing gateway, an error or a spent allowance stops the run for that person and leaves
  everything waiting for the next one. Either way the posting keeps its row and its reason.
- **Greenhouse's pay range is asked for only when a posting is about to be judged**, once.
- **The components**, each between 0 and 1 or nothing:
  - coverage: met 1, partial 0.5, missing 0, unknown skipped, over must-haves and nice-to-haves
    separately;
  - seniority: match 1, the role below the candidate 0.5, above 0.25;
  - stack: the share of the posting's stack that is among the person's skills;
  - domain: 1 or 0 when the company has tags and the person has preferred fields;
  - language: 1 or 0 when the posting asks for French, by whether the person works in it;
  - salary: the middle of the range, as a year's pay, from the floor (0) to the target (1);
  - transparency: a quarter each for a stated salary, a range within Ontario's legal width (or
    above its exemption), a statement on AI in screening either way, and a statement on whether
    the vacancy exists;
  - ghost risk: half for age (full for 30 days, none from 120) and half for the same text not
    having been posted again by the same company;
  - commute distance and office transit as [ADR 0020](0020-geocoding-offices-only-and-the-transit-ladder.md)
    sets them, nothing for a remote job ([ADR 0051](0051-a-remote-job-has-no-commute-to-score.md);
    it was 1 until then), and the profile's neutral credit when no office could be
    located. That case also opens a `needs_review` entry asking the person for the office.
- **The score** is the weighted average of the components that had a value, times 100, in a
  fixed order of components. A weight naming a component that does not exist is an error.
- **Reproducible means the same day.** A posting's age is counted in whole days, so
  `rank_stored` run twice on one day prints the same bytes. It recomputes the components and
  the score from the stored extraction and verdicts, asks no model and notifies nobody.

## Consequences

- A posting whose requirements the model quoted loosely loses those requirements; the stored
  "issues" say so.
- "Unknown" verdicts shrink the base a coverage is computed on, so a posting judged on two
  requirements out of ten can score as high as one judged on all ten. The feed shows the
  verdicts, not only the number.
- A new prompt version makes every posting eligible to be judged again, within the daily
  allowance. Since [ADR 0067](0067-the-judge-says-whether-a-job-is-the-tracks-kind-of-work.md),
  verdicts of a version listed as standing are not: the owner asks for them to be judged again.
- The components' constants (0.5 for below, 30 and 120 days, the four quarters) are choices,
  not measurements. The labelling screen and the eval are what will test them.
