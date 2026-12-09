# 0067. The judge says whether a job is the track's kind of work

2026-12-09. Accepted. Adds to [ADR 0022](0022-judging-and-the-score.md) (what the model is asked
and how the number is made) and changes its consequence that a new prompt version makes every
posting eligible to be judged again; adds to [ADR 0050](0050-the-owner-sets-the-models-in-the-app-and-every-change-is-recorded.md)
(judging again).

## Context

Postings for another line of work reached the top of the feed: a manager of product design, a
strategic finance manager and a manager of customer activation scored above 70 on engineering
tracks. Nothing in the score asks whether the job is the kind of work the track is about. The
seniority verdict compares levels, not lines of work, so a finance role "at your level" earned
full seniority credit; and pay, transparency, the posting's freshness and the commute give points
that say nothing about fit. In the first evaluation, the one non-engineering posting in the set,
which the person rated 2, ranked first. A floor on must-have coverage was weighed and set aside:
coverage did not separate good postings from poor ones in that set, and that posting's coverage
was 0.69.

## Decision

- **The judge gives one more categorical verdict: the kind of work**, of the job against the kind
  of work the track's evidence is about: `same`, `adjacent` (a neighbouring kind on the same
  skills, such as leading the people who do it), `different`, or `unknown`, with the posting's
  words it rests on. Code keeps it only when those words are in the posting; otherwise it is
  `unknown`.
- **A different kind of work keeps a share of its score, and its seniority is left out.** The
  share is the person's (`different_role_factor`, half by default, set under **Settings →
  Ranking**). What it takes off is a line of the breakdown, so the breakdown still adds up to
  the score. `same`, `adjacent` and `unknown` change nothing: an unsure verdict never lowers a
  score, and a posting is never ruled out on it.
- **The prompt is `fit-v2`, and verdicts made with `fit-v1` stand.** They are shown and scored as
  they are, their kind of work reading as unknown, and they are not judged again on their own.
  A version is listed as standing only when the verdicts it made are still sound under the new
  scoring, as these are: `fit-v2` asks everything `fit-v1` did and one thing more.
- **Judging again is the owner's to ask for**, as for a new model (ADR 0050): **Judge them
  again** now also counts the postings judged under earlier instructions that still stand,
  shows the cost, and puts them back in line once agreed. They keep their score until their
  turn.

## Consequences

- A posting for another line of work falls to the lower half of the ranked list once judged with
  `fit-v2`, with the words that put it there shown under its score.
- The postings already judged keep their place until judged again. Judging all of them costs a
  call each and takes the daily number for as many days; setting the worst ones aside (ADR 0066)
  costs nothing.
- A wrong `different` lowers a good posting but does not hide it: it stays in **Ranked**, with
  the words the judge relied on, and a label on it shows the judge was wrong.
- An answer is reused only for the same input, so judging again under new instructions is a new
  call even with the same model.
- The evaluation asks the same judge and scores with the same code, so a run after this measures
  the kind of work with everything else. Runs before it are not comparable.
