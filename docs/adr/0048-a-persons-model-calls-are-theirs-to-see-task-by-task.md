# 0048. A person's model calls are theirs to see, task by task

2026-12-02. Accepted. Adds to [ADR 0008](0008-model-gateway-calls-and-keys.md) (what `llm_calls`
holds) and [ADR 0044](0044-candidate-models-for-judging.md).
A dashboard over 7, 30 or 90 days is added by [ADR 0059](0059-the-ai-usage-page-has-a-dashboard-over-a-period.md).

## Context

Every model call is recorded per person in `llm_calls`: its task, how it ended, its tokens, its
estimated cost and its validated answer. Nothing showed them. How much the day had spent, which
task failed and why, or whether the prompt cache worked, could only be learned by running a
query on the server. The owner asked for an audit trail beside the operations.

## Decision

- **One registry of model tasks** (`apps.llm.registry`): each task's name as calls are recorded,
  a label and purpose in plain words, and the scheduled tasks that make its calls. A test keeps
  it in agreement with LLM_TASKS, the schedule, and the gateway's aliases, whose models are now
  also in the settings (`LLM_GATEWAY_ALIASES`) so that a page can name the model behind an alias.
- **The audit is per person.** Every member sees their own calls and no one else's, because
  `llm_calls` is a tenant table and is read in the request's tenant context. There is no
  household total: it would need a reader that crosses tenants. The pages are under
  `/operations/ai`, reachable by every member from the navigation; the operations page itself
  stays the owner's, with a summary of the owner's own calls and an "AI" mark on each scheduled
  task that calls a model.
- **What is shown**: for each task, the last day and month (calls, answered, failed, not sent,
  the reasons for failures, tokens, the share of the prompt read from the cache, cost, cost per
  usable answer, average wait), the daily limits and how much of each the last day used, thirty
  days a day at a time in the person's own time zone, and each call with its stored answer.
- **The answer is shown as text**: it came from a model reading untrusted text (project rule 6).
- **Two charts, never two scales on one**: calls a day by how they ended, and cost a day, each
  with a table of the same numbers, since two of the three colors are below 3:1 on the light
  surface.
- **The routes take the task as a query parameter**, so that the only path parameter is a call's
  id, which the isolation suite tries with every tenant's ids.

## Consequences

- The overview reads `llm_calls` several times per task; with a person's few hundred calls a
  day this is immediate. Past tens of thousands of rows a day it would need a summary table.
- What was sent is not shown yet: `llm_calls` holds no prompt, by design. ADR 0049 rebuilds it.
