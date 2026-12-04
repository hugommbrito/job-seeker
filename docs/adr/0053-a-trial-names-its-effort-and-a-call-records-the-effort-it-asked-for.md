# 0053. A trial names its effort, and a call records the effort it asked for

2026-12-04. Accepted. Adds to [ADR 0050](0050-the-owner-sets-the-models-in-the-app-and-every-change-is-recorded.md)
("The owner can try one call on another model", "A call records the alias it asked for").

## Context

A trial sent a call's input to another model at the effort its task was set to. Effort is half
of the choice: a smaller model often needs a higher one, and the owner asked to compare a
candidate at medium, high and xhigh before moving a task to it. A trial could not ask for an
effort, and a second trial of the same model would only have returned the first one's answer,
since a stored answer was reused for the same input and alias whatever the effort.

## Decision

- **A trial may name an effort**, one of those a task can be set to; without one it asks the
  task's own. The trial form starts at the effort of the call being tried.
- **Every call records the effort it asked for**, beside its alias, and the call's page shows it
  over each answer.
- **A stored answer is reused only for the same alias and effort**, and the database holds one
  answer per input, alias and effort. A call recorded before efforts were recorded has none, and
  counts as its task's default effort, as a call with no alias counts as its default alias.

## Consequences

- One input can have several stored answers from one model, one per effort, so the call's page
  shows them side by side.
- After the owner changes a task's effort, a task that runs again over an input already answered
  at the old effort asks the model again, where it used to reuse the answer. Judging again
  (ADR 0050) still looks only at the model: a change of effort alone puts nothing back in line.
- The trial's cost estimate still comes from the original call's tokens. Another effort writes
  more or fewer, so the figure is a guide.
- The migration adds a column with a default and widens a unique index by that column. Every
  existing row keeps an empty effort, so the index stays satisfied.
