# 0059. The AI usage page has a dashboard over a period, grouped four ways

2026-12-08. Accepted. Adds to [ADR 0048](0048-a-persons-model-calls-are-theirs-to-see-task-by-task.md)
(what the audit shows) and uses the origin of a call from
[ADR 0058](0058-each-model-task-has-daily-limits-of-its-own-for-the-schedule-and-for-what-a-person-asks.md).

## Context

The AI usage page showed the last day against the limits, and each task's last day and month.
What the month cost overall, whether it was more than the month before, when in the day the
calls were made, and how the cost split between the feed and preparing applications could only
be pieced together task by task, or not at all.

## Decision

- **One request** (`GET /api/ai/dashboard?days=7|30|90`) sums the person's calls over the last
  7, 30 or 90 days of their own time zone, today included, and the same number of days before
  them, to compare. Like the rest of the audit it is the person's own: `llm_calls` is read in the
  request's tenant context, and every member sees it, the guest included.
- **Six figures** lead it, each beside the period before: cost, calls that reached the model,
  cost per usable answer, the share failed or not sent, the share of the prompt read from the
  cache, and the calendar month so far with its cost at the same pace to the month's end. A
  share compares by points, not by a ratio of ratios.
- **Days and hours are drawn by origin**: cost a day and calls a day, and calls by hour of the
  day, each split between what runs on a schedule and what the person asked for, the question
  the daily limits answer. Two charts, never two scales on one (ADR 0048). The two origins take
  the dataviz palette's first two slots; the outcomes' colours are not drawn on this page, so
  the same hue never means two things on one screen. Each chart has a table of its numbers.
- **The same calls are grouped four ways**: by task, by kind of work, by model and by origin,
  measured in cost, calls or tokens, as ranked bars in one hue with a table of every figure. A
  kind of work is read from the entity a call was for (the feed, an application, a CV, a letter,
  email, tags, a posting added, a CV import, an office lookup), so it counts every task the work
  took. A call not sent is listed under the model its alias names.
- **How calls ended** lists answered, failed and not sent, with the most common reasons in
  words; a gateway's refusal is named by its cause.
- **Embedding batches are in the cost and the volume**, since they are paid for and recorded,
  though not in the daily limit (ADR 0058).
- **The charts are drawn at the width they are shown at**, measured in the browser, so that
  their text keeps its size from a phone to a wide screen.

## Consequences

- Each load runs a handful of grouped queries over up to 180 days of the person's calls, on the
  index `llm_calls` already has; at a few hundred calls a day this is immediate.
- The projection is a straight line from the month so far: a backlog judged in its first days
  overstates it. It is shown only once the month is a day old.
- A trial of another model keeps the entity of the call it tried, so it counts under that kind
  of work.
