# 0047. The companies a saved search names are followed once their own board is found

2026-12-02. Accepted. Changes what [ADR 0017](0017-adzuna-is-discovery-only.md) left to the
person ("the whole text comes from the employer's own board when the same job is there") and
adds to [ADR 0018](0018-admin-on-an-internal-host-and-a-shared-catalog-of-companies.md) (who
adds to the catalog).

## Context

An aggregator's posting is only its first lines and is never judged (ADR 0017), so the ranked
list held only the boards of companies a person had added by hand, however many employers their
saved searches found. The same job is usually on the employer's own board on Greenhouse, Lever
or Ashby, which the app reads whole. The owner asked for those companies to be followed
automatically, and listed apart from the ones they added.

## Decision

- **Looking for a board.** For an employer the searches named that is in no catalog company, an
  hourly task tries the employer's name joined and hyphenated as the board's name on each of
  the three systems, with each system's public board read (project rule 7). Three employers a
  run, the most named first; at most six requests each, paced and paused like any reading.
- **A board is taken only when a job the search found is on it under the same title**, compared
  as duplicate linking compares titles. A board that answers without such a job is recorded as
  unconfirmed and not taken: a board of a similar name is most often another company's.
- **A board that is not there is an answer, not a failure.** A 404 under a guessed name does not
  count toward pausing the source. A source that asks to stop (429, 403) or is busy leaves the
  employer unrecorded, to be looked for at the next run.
- **What was found is kept in a shared table** (`EmployerProbe`): the employer's name, the
  outcome and the company, never which person's search named it. An employer is looked for once
  a month at most; one found is never looked for again, and a later result under its name
  reaches the same company even when the catalog knows it by another name.
- **The catalog grows by discovery**, under the aggregator's name for the employer, within the
  same cap of 300 companies as members' additions. A full catalog stops the looking.
- **Following.** Each person whose searches named a company with a readable board follows it,
  marked as followed for them, unless they follow it already, hid it, or once stopped following
  it. Stopping is recorded per person (`Unfollowed`), by company and by name, so the same
  employer on another board is not followed again either.

## Consequences

- Following a company brings in every open posting on its board, not only the ones the search
  found. The filters and the order by closeness to a track decide what is judged first.
- Companies whose boards are elsewhere (a careers site of their own, another system) are not
  found; their aggregator postings stay unjudged, as before.
- A person who stopped following a company before this was deployed has no record of it; a
  search that names it can follow it again once.
- Each guessed name costs a request to a public API that answers 404 when there is no board.
  At three employers an hour this stays well under the gap each source is given.
