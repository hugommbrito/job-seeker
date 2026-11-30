# 0034. The CV writer is measured with the app's own checks, and a verb the sources use may stay

2026-11-30. Accepted. Adds the CV-rewriting set of the implementation plan, section 5.6 ("small
synthetic sets cover the other three tasks"), and refines the verb rule of
[ADR 0032](0032-a-tailored-cv-is-held-to-its-sources-in-code.md).

## Context

The tailored CV needs a way to see how often the writer's lines are refused, and why, before a
person meets those refusals one by one. Writing the set showed a flaw in ADR 0032's verb rule:
"no plainly stronger verb anywhere in the line" also refused the person's own words. A bullet
reading "Supervised the contractor who built the dashboards" names a stronger verb for what
someone else did, and so does "Reviewed every release before it shipped". A faithful rewrite of
either was refused.

## Decision

- **The grade is the app's own checks** (`apps.cv.claims`): for each call, how many proposed
  lines may stand, how many claim more than their sources' level, how many bullets got no
  proposal, and how many came back unchanged, with every problem counted. No second judge: the
  eval measures what the person will see.
- **The set** (`evals/rewriting/synthetic-v1.json`) is made up: four cases, English and French,
  built to tempt the writer: supervised work in front of a hands-on requirement, a posting tool no
  bullet names, exact numbers, and an instruction planted in a requirement.
- **`manage.py eval_rewriting`** prints its plan and sends nothing without `--run`; `--writer`
  tries another alias. A failed call is counted, never scored. It stores nothing and is outside
  the app's count of calls, like the other evaluations (ADR 0024).
- **The verb rule, refined.** The opening verb is held to the level as before. Further in, a
  stronger verb is a problem only when the sources do not use it themselves. In a cover letter, it
  is a problem also when the person is its subject ("I built", "j'ai conçu"), even if a source
  uses it for someone else.
- A test returns every English bullet of the set unchanged and requires that none be refused: the
  checks must never raise a false alarm on the person's own words.

## Consequences

- A rewrite may now repeat "who built" from a supervised bullet. It still cannot open with "Built",
  nor add a strong verb its sources do not have.
- Running the set costs model calls (twelve at the default three repeats); it is run by hand.
