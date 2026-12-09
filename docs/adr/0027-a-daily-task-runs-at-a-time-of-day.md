# 0027. A task that runs once a day runs at a time of day

2026-11-29. Accepted. Refines "One schedule, in settings" of
[ADR 0007](0007-background-work-and-dependency-versions.md). Its last consequence, for shorter
tasks, is refined by [ADR 0064](0064-the-scheduler-keeps-when-each-task-last-ran-on-the-server.md).

## Context

Every scheduled task was given an interval, and the scheduler counts an interval from the
moment it started. It starts again at every deploy and keeps nothing in between. For tasks
that run every few minutes that costs a few minutes. For `operations.housekeeping`, the one
task with an interval of a day, it means the task runs only if a whole day passes without a
deploy. While the app is being worked on, that can be never: expired sessions, old throttle
windows and old run records are then never cleared.

Whether it had in fact run on the deployed instance was not known when this was decided. A
time of day is right in both cases, so the answer was not waited for. (It had not: on
2026-11-29 the instance showed that the task had never succeeded. The runbook, section 9.14,
has the record.)

## Decision

- A scheduled task whose interval is six hours or more names a time of day (`at`, in UTC), and
  the scheduler runs it then, whenever it was last started. `operations.housekeeping` runs at
  09:15 UTC.
- Its `interval` stays beside it, because that is still how `/api/operations` decides that a
  task is overdue.
- A test fails if a task with a long interval is added without a time of day.

## Consequences

- A deploy during that one minute skips that day's run. Operations shows the task as overdue
  after two days without a success, which is when it would matter.
- Shorter tasks keep their intervals: restarting their count at a deploy delays them by less
  than one interval.
