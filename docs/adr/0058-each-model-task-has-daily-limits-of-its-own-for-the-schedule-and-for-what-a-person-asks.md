# 0058. Each model task has daily limits of its own, apart for the schedule and for what a person asks

2026-12-08. Accepted. Adds to [ADR 0008](0008-model-gateway-calls-and-keys.md) (the per-user
cap on model calls) and [ADR 0050](0050-the-owner-sets-the-models-in-the-app-and-every-change-is-recorded.md)
(the limits are the owner's settings). Replaces the email allowance of
[ADR 0040](0040-a-message-is-read-into-one-kind-with-its-own-words.md) (`MAIL_READS_PER_DAY`)
with the email reader's own limit, at the same default.

## Context

One cap counted every model call a person made in any 24 hours, whatever task made it; only
reading email had an allowance of its own inside it. The scheduled work (reading and judging the
feed's postings, reading email, suggesting sector tags) runs from the early morning and used
nearly the whole day's calls by mid-morning. In the evening, when the person prepares
applications, an application's analysis, a tailored CV and a cover letter were refused for the
rest of the day.

A limit per task is not enough on its own. Preparing an application asks the same two tasks as
the feed (`extractor` reads the posting when the feed has not, `fit-judge` judges it against
the experience bank), so a limit on `fit-judge` would hold back the evening's analysis as much
as the morning's feed.

## Decision

- **Every call records its origin** (`llm_calls.origin`): `automatic` when the schedule started
  the work it is for, `asked` when a person did. A retry of what a person asked for (a sweep of
  a stalled capture or CV import) is still `asked`; a trial of another model is the owner's,
  whatever the task. Each caller of `run_task` names it; the registry lists the origins each
  task's calls can have.
- **Each task has two optional daily limits of its own**, one per origin, counted over the same
  rolling 24 hours as the account's limit and inside it. Empty means the task has no limit of its
  own for that origin. The defaults are in LLM_TASKS (`automatic_per_day`, `asked_per_day`): the
  email reader's automatic limit defaults to 40, as `MAIL_READS_PER_DAY` did, and no other task
  has one. They are the owner's settings (`task:<name>` rows), like a task's model, recorded
  when changed, read at each call.
- **A call held back by its task's limit ends as `over_budget`**, the outcome of the account's
  limit, so every caller already leaves the work waiting for the next day (project rule 8). Its
  reason says which: `over_task_limit` for the task's, `over_budget` for the account's. The
  account's limit is checked first.
- **The account's limit stays**, as the backstop for every task together. An embedding batch is
  no longer counted in it: it was counted but never held back by it, and it has its own
  allowance of texts (`EMBEDDINGS_DAILY_TEXTS_PER_USER`).
- **The AI usage page says how many calls are kept for what a person asks**: the account's
  limit less the tasks' automatic limits, when every task that runs on a schedule has one; when
  one has none, that the schedule can use every call, naming the tasks without one. Each task
  shows its use against its own limits; the owner sets them all in one form.
- **Existing calls are given an origin from the kind of entity they were for**, the only fact
  that tells them apart in a row made before this: an application, a posting analysis, a CV
  build, a cover letter, a posting a person added, an office lookup or a CV import is `asked`;
  the rest are `automatic`. An old trial keeps the origin of the call it tried. The owner's
  email allowance, if set, moves to the email reader's automatic limit.

## Consequences

- Nothing changes until the owner sets limits: only the email reader has one by default. To
  keep calls for the evening, the owner gives the scheduled tasks automatic limits that add up
  to less than the account's limit; the page shows the difference as it is typed.
- The postings judged a day (Settings → Ranking) still bound the feed's judging. An automatic
  limit on `fit-judge` below it leaves the rest in line, judged on the following days.
- Each check counts the person's calls of the last day once more, by task and origin, on the
  index `llm_calls` already has; a few hundred rows a day make it immediate.
- The limits are set for every member together, as the account's limit is; a member's own use
  is counted apart, since `llm_calls` is a tenant table.
