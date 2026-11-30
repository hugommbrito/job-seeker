# 0016. A source's pacing, its breaker and a board's schedule live in the database

2026-11-29. Accepted. Settles how the second item of Phase 2 in the implementation plan,
section 7, is built for the three board sources, and refines section 6 ("its own breaker (state
in `source_state`; Celery only schedules and spaces the work)").

## Context

The rental monitor kept each source's rate limiter in the process, which one long-lived process
could afford. Here the worker runs several processes and is replaced at every deploy. The Phase 1
deploy also showed what a timer in the scheduler is worth: `operations.housekeeping` runs
"every 24 hours from when the scheduler started", and the scheduler's state is lost with its
container.

## Decision

- **A request claims its slot in `source_state`.** Under a row lock, a request takes the
  source's next free moment and moves it on by the floor (two seconds) plus a random extra (up
  to three). It then waits for its slot outside the transaction. Two processes can therefore
  never ask one source closer together than the floor. A caller that would wait more than
  thirty seconds gives up and comes back at the next run.
- **A pause is a row, with an end.** A 429 or a 403 pauses the source at once for six hours,
  one polling interval; three failures in a row pause it for one hour. The pause ends by itself.
  The owner is notified once per pause, not once per run.
- **A board's due time is a column on its company.** `sources.poll_boards` runs every fifteen
  minutes and reads up to twelve boards that are due, taking a lease on each so that two runs
  never read the same board. A board that was read, or that failed, is due again in six hours
  plus up to thirty minutes. A deploy resets nothing.
- **A posting is closed after two consecutive complete readings without it.** A reading that
  failed, or that the source refused, is not an absence.
- **A redirect from a documented API is an error**, not something to follow, and an error never
  carries the query string, where some sources take their key.
- **What a company chose not to list is not collected.** An Ashby posting with `isListed` false
  is reachable by direct link only; it is counted on the run as "not listed".

## Consequences

- Polling works the same on one process or four, and across deploys.
- One more scheduled task writes a run record every fifteen minutes.
- Lever's European instance has another host; a company there answers 404 and its run says so.
- Lever's format is from its documentation only. `manage.py probe lever <site>` is the check,
  and is a runbook step. (Run on 2026-11-29 against a live board: every entry was understood.
  The runbook, section 9.3, has the record.)
- The same reasoning applies to every other daily job. `operations.housekeeping` is still on an
  interval; whether it has ever run on the server is an open question for the operator.
  (Settled by [ADR 0027](0027-a-daily-task-runs-at-a-time-of-day.md).)
