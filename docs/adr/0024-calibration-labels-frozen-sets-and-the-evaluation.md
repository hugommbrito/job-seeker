# 0024. Calibration: blind labels, frozen sets, and an evaluation that sends nothing unasked

2026-11-29. Accepted. Builds section 5.6 of the implementation plan and Phase 2, item 6
("labelling screen, `eval_ranking`, per-model report"), and settles what they leave open.

## Context

The plan fixes what is measured (precision at k, rank correlation, must-have agreement, three
repeats, a paired bootstrap) and the rule for a cheaper model. It leaves open how labels are
gathered without the ranking influencing them, what a "frozen" set contains, how a run relates
to the app's own code and records, and what happens when a call fails. Every run costs money
and reaches an outside service.

## Decision

- **Labels are given blind.** The labelling screen and its route return no score, no verdict
  and no reason for a ruling. The sample is drawn evenly from three places (ruled out by a
  filter, passed and not judged, judged) and shown mixed, so that the order says nothing
  either. A label is a fit from 1 to 5 and a verdict on each must-have that the stored reading
  found; a posting never read is labelled on fit alone. Hidden companies and aggregator
  snippets are not offered.
- **A label remembers where the posting stood when it was first labelled**, and keeps the
  posting's words for each requirement, so that a later reading that numbers requirements
  differently can still be matched.
- **A frozen set is one file with everything a score depends on**: each posting's text and
  fields, the person's evidence and settings, each office the catalog had located, repost
  counts, company tags, and the day. A run uses the set's day for a posting's age, so the same
  set scores the same next month. Transit stops are read from the instance the run happens
  on. **The home's coordinates are left out unless asked for** (`--with-home`); without them
  the distance from home has nothing to go on, as for a person who set no home.
- **A set is a person's data and lives outside the repository.** `freeze_labels` prints it;
  where it is kept is the owner's choice (`private/evals/`). Two made-up sets are tracked in
  `evals/`, a test requires every set there to be marked synthetic, and the image carries
  them so the commands can be tried where they run.
- **A run is made of the ranking's own functions** (filters, reading, checks, verdicts,
  score), not of copies. A test freezes postings the app has judged and requires the run to
  give the same score and components, to the digit.
- **A run stores nothing and reuses nothing.** The app never pays twice for the same input; a
  run exists to ask the same thing several times. Its calls are therefore not in the app's
  record of calls and do not count against a person's daily limit. They appear in the
  gateway's spend log, and the run prints its own count, tokens and estimated cost.
- **Every labelled posting that passes the filters is judged in a run**, including those the
  app had not reached. Whether the queue's order is good is a different question from whether
  the judge is, and the labels of the unjudged are what answers it.
- **Nothing is sent without `--run`.** Without it the command prints the calls it would make
  and stops. With it, one case goes first for each variant, and a failure of the service
  there stops everything. A comparison refuses to start without `--max-drop`: the threshold
  is fixed before the numbers exist and printed beside them.
- **A failed call is left out of that repeat and counted, never scored as zero.**
- **The numbers.** Precision among the first k shown (a posting ruled out is never shown);
  Spearman's correlation with the labels, with a posting ruled out below every scored one;
  agreement on labelled must-haves that the reading found; and, apart, how often a must-have
  was given more than the person gave it, because that is the error that can reach a CV. A
  label of 4 or 5 counts as relevant. Intervals are 95%, from resampling the cases with a
  fixed seed; a candidate's difference from the baseline is taken over the same resampled
  cases.
- **The rule for a cheaper model** is the plan's, applied to every number: the baseline stays
  unless each interval of a difference excludes a drop larger than the threshold. A number
  that could not be computed keeps the baseline.
- **No candidate alias is added now.** Which model to try is the owner's choice, and an alias
  needs the gateway's configuration, and the worker's key allowed to call it.
- **The reading has its own small evaluation** (`eval_extraction`) on a made-up set with known
  facts. Sets for email classification and CV rewriting wait for those tasks to exist.

## Consequences

- With 30 to 50 labels the intervals are wide, as the plan says. The tool prints them rather
  than a verdict that sounds surer than it is.
- A run's cost is outside the app's own accounting. The gateway's budget still bounds it.
- A model the price table does not list is priced as the default model, which overstates a
  cheaper candidate's cost. The report says which models were priced that way.
- Must-have agreement covers only requirements the reading found again. The report cannot
  count a labelled requirement the reading missed as a wrong verdict; `eval_extraction` is
  what measures the reading.
- A hidden company is not a filter the evaluation knows about: a set frozen from a person who
  hid a company runs as if they had not.
