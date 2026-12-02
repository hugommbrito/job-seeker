# 0045. A person's own focus and tags on a company they follow

2026-12-02. Accepted. Adds to [ADR 0022](0022-judging-and-the-score.md) (the components and the
pool) and [ADR 0018](0018-admin-on-an-internal-host-and-a-shared-catalog-of-companies.md)
(the shared catalog).

## Context

Every company a person follows counted the same: its postings waited in one line ordered by
closeness to a track, and its tags came only from the shared catalog, which members cannot
edit. A person wants to say that one company matters more to them than another, to group the
companies they follow by sector, and to see apart the ones they added and the ones the app
followed for them (ADR 0047).

## Decision

- **The follow carries the person's view**: where it came from (`manual` or `auto`), a focus
  (`more`, `normal`, `less`) and their own tags. All three are on the per-user row, never on
  the shared company, so one member's view changes nothing for another.
- **Focus orders the queue.** Postings of a company followed with more focus are judged
  before every other, those with less focus after every other, and within each group the
  closest to a track still come first.
- **Focus is a score component**, `companyFocus`: 1 for more, 0 for less, nothing for normal,
  so that a normal company is scored exactly as before. Its default weight is 10. It is a
  lean of the person's, not a fact about the posting, and the breakdown shows it only when it
  counted.
- **A component added after people could save their weights reads at its default** when a
  stored set lacks it (`ADDED_LATER`). Read as zero, it would be off for everyone who had ever
  saved, with nothing to say so. A weight the person saved, zero included, is kept.
- **Own tags count with the catalog's** for the domain match. They are lower case, at most five,
  a word or two each.
- **A change of focus or tags gives the company's judged postings their score again at once**,
  from the stored verdicts, with no call; waiting for the next run would show stale numbers.
- **The evaluation freezes the person's focus and tags** with each case, so a frozen case
  still scores exactly as the app scored it.

## Consequences

- A migration adds six columns to the per-user follow table, each with a database default.
- Focus lifts a score toward 100 or lowers it toward 0 by at most its weight's share; with
  the default weights a posting at 60 moves to about 64 with more focus and 55 with less.
- Unfollowing still deletes the follow, and with it the focus and tags.
