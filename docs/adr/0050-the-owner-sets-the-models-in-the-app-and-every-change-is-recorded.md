# 0050. The owner sets the models in the app, every change is recorded, and a new model is not held back by the evaluation

2026-12-02. Accepted. Changes [ADR 0024](0024-calibration-labels-frozen-sets-and-the-evaluation.md)
("the baseline stays unless…") from a gate into advice, and adds to
[ADR 0044](0044-candidate-models-for-judging.md) and
[ADR 0048](0048-a-persons-model-calls-are-theirs-to-see-task-by-task.md).
Each task's own daily limits are added to these settings by
[ADR 0058](0058-each-model-task-has-daily-limits-of-its-own-for-the-schedule-and-for-what-a-person-asks.md).

## Context

Each task's model and effort were environment variables, and the daily limits too: changing
one meant a redeploy. The owner asked to change them in the app, beside the audit of the calls.
ADR 0024 lets a cheaper model replace the current one only when the evaluation excludes a drop
larger than a threshold. With the thirty to fifty labels a person gives, its intervals are wide,
and the usual answer is "keep" for want of certainty: a hard gate would rarely open. The owner
chose a free change, with confirmation and the evaluation shown.

## Decision

- **Settings are shared rows over the environment's defaults**, validated by their Pydantic
  shape when read; a row that does not fit is ignored with a log line. Per task: an alias among
  the gateway's (never the embedder's, whose vectors only compare with their own model's), an
  effort, and a pause. The daily calls and email reads. Read at each call: a change takes effect
  at the next call. Only the owner changes them, and never the guest.
- **A change of model is free, with confirmation.** The confirmation shows the last evaluation of
  that alias for that task (kept by `eval_ranking`: the decision, the measures in doubt, the
  threshold and the number of cases), or says it was never evaluated, and whether the worker's
  key may call it. The evaluation advises; it no longer decides.
- **Every change is recorded** (what, when, from and to) and marked on the task's history, so a
  change in cost or in failures can be read beside the change that caused it.
- **A call records the alias it asked for**, and a stored answer is reused only for the same
  alias. A call recorded before that has no alias and counts as its task's default. So judging
  again after a change of model asks the new model, while judging again with the same one costs
  nothing.
- **Judging again** puts back in line the person's judged postings whose verdict came from
  another model than the one set now. It shows the count, the estimated cost with the new
  model's prices and the days it takes at the person's daily number, asks for agreement to the
  cost, and is refused when the count changed meanwhile. Each keeps its score until its turn.
- **The owner can try one call on another model**: its input, built again as ADR 0049 does, is
  sent by the worker to the alias chosen, after a confirmation with the cost estimated from the
  call's own tokens. It is a real call, recorded under that alias and counted in the daily limit;
  the call's page then shows the answers side by side. What the app uses does not change.
- **A paused task sends nothing and records each attempt as paused**; what it was for waits, as
  for a spent allowance (rule 8). Email that waited while paused is read once resumed, however
  many runs it waited.
- **The gateway's budget is read by the worker** from LiteLLM (`/key/info`, answered for the key
  that asks), kept without the key, shown to every member since the key is shared, and the
  owners are told once per budget period at four fifths.
- **The evaluation resolves the settings before its threads start**: the cases run in threads
  that must touch no database.

## Consequences

- A cheaper model can be chosen against the evaluation's advice. The history and the audit
  trail are where its effect shows.
- After the deploy, a retried call whose answer was stored before aliases were recorded is
  reused only while its task keeps its default alias.
- Whether this LiteLLM version answers `/key/info` for a non-admin key is to be verified on the
  server (runbook 12.3); if not, the gauge says why and nothing else depends on it.
- Changing the extractor's model does not read postings again: a reading is shared and kept
  per prompt version. Only judging can be done again from the app.
