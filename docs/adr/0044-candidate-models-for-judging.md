# 0044. Candidate models for judging, a daily call limit the operator can set, and the line in view

2026-12-02. Accepted. Adds to [ADR 0024](0024-calibration-labels-frozen-sets-and-the-evaluation.md)
("No candidate alias is added now") and [ADR 0022](0022-judging-and-the-score.md) ("The pool and
the allowance").

## Context

Judging takes at most the person's daily number (20 by default) and two model calls each, so a
backlog of several hundred postings that passed the filters waits for weeks. Two things bound
the pace: the per-person cap on model calls, which the compose file did not pass to the worker
and so could not be changed on the server, and the cost of the model, the current one for
every task. ADR 0024 left which cheaper model to try to the owner; the owner asked for one.

The feed listed waiting postings in the queue's order without saying so. Nothing told a person
how far down the line a posting was, nor that a posting found only by an aggregator is never in
it.

## Decision

- **Two candidate aliases**, `candidate-sonnet` (Claude Sonnet 5.5) and `candidate-haiku`
  (Claude Haiku 5.5), named after the model and not after a task, so that one alias serves a
  variant for any task. No task asks for them. A candidate replaces the current model only
  through the rule of ADR 0024, by pointing a task's alias at its model.
- **Their prices** are in the price table, so that a run's cost is not overstated as the
  default model's. Haiku's are those for prompts under 100,000 tokens.
- **`LLM_DAILY_CALLS_PER_USER`** is passed to the worker, with its default of 100 kept. It is
  raised for a while to judge a backlog and set back; the gateway key's budget still bounds it.
- **The queue is one query** (`judging.queue`), used by judging and by the feed. It leaves out
  an aggregator's snippet, which judging already set aside before taking from the queue. The
  feed numbers each waiting posting by its place in it, counts the snippets apart, and shows
  the person's daily number and each posting's closeness to its track.

## Consequences

- A comparison run costs the baseline's calls plus each candidate's; the candidates' are a
  half (Sonnet) and a fortieth (Haiku) of the baseline's per token.
- The candidate aliases need the gateway redeployed and the worker's key allowed to call them
  (runbook 12.2).
- A place in line is the place at the moment the page loads. A posting saved to the board is in
  the queue but not in the list, so the places in the list can skip a number.
- Closeness is a cosine between embeddings: only its order means anything, and the feed says so.
