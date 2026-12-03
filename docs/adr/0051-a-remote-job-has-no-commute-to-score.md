# 0051. A remote job has no commute to score

2026-12-02. Accepted. Changes one rule of [ADR 0022](0022-judging-and-the-score.md): the two
commute components gave a remote job full credit.

## Context

`commuteDistance` and `officeTransit` scored a remote posting 1, on the reading that no commute
costs nothing. In practice it was a bonus: with the default weights (6 and 8 of 114) every
remote posting started about seven points ahead of a hybrid one in the home city, whose commute
scored about half. A first evaluation on real labels showed a remote posting the person rated
2 at the top of the list for that reason alone. The owner also pointed out that a remote role
draws applicants from everywhere, so a local one is often the better chance, not the worse.

Three options were simulated on that evaluation's components: remote left out of the commute
(neutral), and the same with a penalty for remote of 0.5 or 0 under a new weighted component.
Leaving remote out kept the agreement with the labels within noise and removed the bonus. The
penalties lowered the agreement sharply, because the labels rate how much a job is wanted, not
the chance of getting it.

## Decision

- For a remote posting both commute components return nothing, so they leave the weighted
  average, as any component with nothing to go on does. The commute now only compares offices
  with one another.
- A hybrid or on-site posting is unchanged, including the neutral credit for an office nobody
  could locate.
- The feed leaves the two components out of a remote job's breakdown, rather than showing
  "nothing to go on", which would read as missing data.
- No preference between remote, hybrid and on-site work is added. A person who wants one can
  ask for it as a component of its own, set in the profile and neutral by default.

## Consequences

- Remote postings lose the bonus and local ones are compared on the rest. Stored scores change
  only when they are computed again: `manage.py rank_stored` does it with no model call.
- Evaluation runs made before this score remote postings the old way; compare runs made on the
  same side of the change.
