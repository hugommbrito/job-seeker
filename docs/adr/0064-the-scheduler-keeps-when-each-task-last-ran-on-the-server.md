# 0064. The scheduler keeps when each task last ran on the server

2026-12-08. Accepted. Refines [ADR 0027](0027-a-daily-task-runs-at-a-time-of-day.md), whose
last consequence ("restarting their count at a deploy delays them by less than one interval")
holds for one deploy and not for several.

## Context

`beat` kept its schedule in `/tmp`, inside its container, which every deploy replaces. Celery's
scheduler gives a task it has no record of a last run of "now", so after a deploy each task
waited one whole interval, counted from the deploy, before it ran. One deploy delays a task by
less than an interval. Deploys closer together than an interval put the count back to its start
each time, and the task does not run until they stop: after an evening of deploys a few minutes
apart, **Operations** showed the tasks that run every 30 minutes as `overdue`, with no success
in two intervals, while the worker and the tasks that run every minute were working. No work was
lost, since each task asks the database what is due, but all of it waited.

## Decision

- **`beat` keeps its schedule in a directory of the server**, `/data/job-seeker/beat`, mounted
  at `/var/lib/beat` in that service alone, made by hand before the deploy and owned by the
  image's user (runbook 7.5), like the schema owner's credential and the mail key. Celery then
  carries each task on from its last run across a restart: one that came due while `beat` was
  down runs once when it is back, and the others when their interval comes.
- **A directory `beat` cannot write to does not stop the schedule**: the entrypoint keeps it in
  `/tmp`, as before, and says so in the log. A skipped step costs what every deploy cost until
  now, never the scheduled work itself.
- Tasks of six hours or more keep their time of day (ADR 0027): kept on the server, a daily
  interval would run, but at an hour set by whichever deploy came first.

Not chosen:

- **A Docker named volume** needs no step on the server: Docker gives a new volume the owner of
  the image's directory. Its name and life would be Coolify's, apart from the app's other files
  on the server, and how Coolify keeps a compose file's volumes is not something this runbook
  has tried. One command before a deploy is the cheaper unknown.
- **A schedule in the database** (`django-celery-beat`) adds a dependency and catalog tables to
  keep a few times that are worthless a day later.
- **Starting each count from the task's last recorded run** (`operations_taskrun`) needs no file,
  but is code inside Celery's scheduler that an upgrade can break. **Running every task when
  `beat` starts** runs them all at every deploy.

## Consequences

- One step on the server: before the deploy that brings this, and before the first deploy of a
  new server.
- After a stop longer than an interval, every task that came due runs as soon as `beat` is back,
  each once. Each scheduled task asks the database what is due (a board's next reading, a saved
  search's day, a person's digest, a mailbox's wait after a failure, the day's model calls), so a
  late run does what the missed one would have, and none of it twice. A housekeeping run missed
  at 09:15 runs at the restart instead of the next day.
- The database backups are scheduled by Coolify, not by `beat`, and do not change.
- Still exactly one `beat`, as before: two would share the file.
