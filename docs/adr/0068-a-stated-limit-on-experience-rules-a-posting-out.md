# 0068. A stated limit on experience rules a posting out

2026-12-09. Accepted. Adds a hard filter to [ADR 0022](0022-judging-and-the-score.md)'s
ranking and a fact to the shared reading of a posting; readings made before it stand.

## Context

Some postings accept no one past a certain amount of experience: a new-graduate programme open to
those who finished within the last eighteen months, a junior role "for up to two years of
experience". Such a posting was judged like any other: the seniority verdict called it "below",
worth half its credit, the same as any posting a level down, and the limit itself appeared only
among the risks, which are not scored. The reading recorded the least experience a posting asks
for, never the most.

## Decision

- **The reading (`posting-v2`) records the most experience a posting accepts**, with the
  posting's words, and only when the posting states it as a condition. The top of a range such as
  "3-5 years" is not a limit. Code drops a limit whose words the posting does not hold, one below
  the least the posting asks for, and one past sixty years.
- **The person gives their own years of experience** under **Settings → Filters**. It is theirs
  to state, not worked out from the dates of their roles.
- **A posting whose limit is below those years is ruled out** with the reason `experience_cap`,
  the limit and the person's years. A posting that states no limit, or a person who gave no years,
  is never ruled out and never asked about: a limit is rare, and its absence is no gap to fill.
- **Readings made with `posting-v1` stand.** They are used as they are, their limit reading as
  not stated, and a posting is not read again for it. A reading is made with `posting-v2` when a
  posting is first read or its text changes. Where a posting has both, the newest is used.

## Consequences

- Postings read from now on are checked against the limit; the ones read before are not, until
  their text changes. Reading them again would cost a call each and was not asked for.
- A limit misread from loose wording rules out a posting the person might want. It is held to
  the posting's words, and the ruled-out list shows the limit and the years compared.
- The reading evaluation counts the limit as an eighth fact, and its made-up set has a ninth
  posting that states one, so its "facts right" is not comparable with runs before this.
