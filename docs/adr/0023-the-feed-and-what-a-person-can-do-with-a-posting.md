# 0023. The feed: reached through a person's own rows, and shared rows are never deleted

2026-11-29. Accepted. Builds the feed of the implementation plan, Phase 2, item 5 ("feed with
the full breakdown, save to board, thumbs, hide company, `needs_review` queue"), and settles
what that line leaves open.

## Context

Postings are shared; what a person sees of them is not. The feed has to show one person's
ranking without becoming a way to read the catalog, and four actions on a posting had no
defined effect yet. Building it also showed that a shared row cannot be deleted by the
application: Django removes dependent rows itself before the row, and under row-level security
it sees only the rows of the person it is acting for. The database then refuses the delete on
the first other person's row.

## Decision

- **A posting is reached only through the person's own score row.** Every route names that
  row, never the posting, so a posting the person's ranking never considered cannot be asked
  for. The guest has no rows and so an empty feed.
- **Three lists, and nothing left out of all three.** Ranked (judged, by score), not judged
  yet (with the reason, or "waiting its turn"), and ruled out (with the filter and the fact).
  A posting that closed leaves all three. A posting saved to the board leaves the first two.
- **Saving copies.** The application gets its own copy of the posting, with the score and its
  breakdown on that day, and the score row points at the application. Nothing that happens to
  the posting later reaches the copy. Deleting the application puts the posting back in the
  list.
- **A thumb is kept and changes no score.** It is evidence for the next labelled set
  (plan, 5.6), not an input to the current ranking.
- **Hiding a company is the person's own filter.** It is stored per person, by the catalog
  company when there is one and by the normalised name always, so it also covers the same
  employer found through an aggregator. The person's open postings of that company are ruled
  out at once, with the reason `hidden_company`, and every later ranking run keeps them out.
  Showing the company again takes effect at the next run.
- **An office a person supplies is the company's, for everyone.** The `needs_review` entry
  asks for an address; with coordinates the office is used at once and recorded as placed by
  hand, without them it waits for the geocoder or the owner
  ([ADR 0020](0020-geocoding-offices-only-and-the-transit-ladder.md)). This follows
  [ADR 0018](0018-admin-on-an-internal-host-and-a-shared-catalog-of-companies.md), where a
  member may add a company. A home is never involved.
- **A shared row that people's rows point at is never deleted.** A company is switched off
  and a posting is closed. The admin refuses to delete either, and a test fails if a shared
  table referenced from a per-user table becomes deletable there. Database-level cascades were
  tried and set aside: Django 6.1 allows them only when every relation of the model and of the
  model it points at is database-level too, which the `user` reference on every per-user table
  is not.
- **A posting's address is followed only when it is a web address.** It comes from outside;
  anything else is shown as text. An aggregator's posting carries the credit its terms ask for
  ([ADR 0017](0017-adzuna-is-discovery-only.md)).

## Consequences

- A wrong office typed by one member moves every member's commute score for that company until
  the owner corrects it in the admin. Accepted for an instance of people who know each other.
- Removing a company for good needs SQL as the schema owner, which sees every person's rows.
  There has been no need for it; switching a company off stops its board being read.
- The demo's feed is empty, so there is nothing to screenshot from the demo tenant until the
  demo gets synthetic postings of its own.
- Hiding by name means two different employers with the same normalised name are hidden
  together.
- Since [ADR 0037](0037-a-company-shown-again-has-its-postings-back-at-once.md), showing a company again takes effect at
  once and gives a judged posting its score back.
- Since [ADR 0066](0066-a-posting-is-set-aside-with-a-reason-and-what-a-person-answered-is-labelled-first.md), the thumbs
  are replaced by setting a posting aside with a reason, which rules it out until it is put back.
