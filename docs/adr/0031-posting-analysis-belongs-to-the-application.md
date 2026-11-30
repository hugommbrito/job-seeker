# 0031. A posting analysis belongs to the application and reuses the feed's readings

2026-11-30. Accepted. Builds the second item of Phase 3 in the implementation plan, section 7:
"posting analysis: requirements and keywords against the bank, coverage and gaps".

## Context

The ranking already reads a catalog posting's requirements once for everyone (ADR 0022) and
judges them against one person's evidence. But a person applies to postings the ranking never
saw: one captured by hand, one typed in, one from before the feed existed. And the tailored CV
of the next slice needs the same two readings for whatever posting it is built for.

## Decision

- **An analysis is per application**, one row each, and reads the application's frozen copy of
  the posting. It works the same whatever the posting's origin, and it survives any reset of the
  catalog, as the copy does.
- **Two readings, the ranking's own.** The requirements come from the same extraction task and
  checks as the shared reading, and the verdicts from the same judging task and checks, against
  the evidence of one track. A requirement met only by led or supervised evidence for hands-on
  work is partial here too.
- **Reused when they are the same.** When the application was saved from the feed and the feed's
  posting has the same text, the shared reading is used; when the feed also judged it at the
  current prompt version for the same track, its verdicts are used. Then no call is made.
- **The track** is the one the person picks, else the one the feed matched, else their first
  active track.
- **Worked out on reading, never stored:** coverage of the must-haves and of the nice-to-haves
  (met 1, partial 0.5, missing 0, unknown left out, as in the score), the gaps (must-haves with
  nothing in the bank), what is left unknown, and the posting's tools split by whether a bullet of
  the bank names them. A change to the bank shows at once.
- **The language** of the posting is the source's when it says, else a count of common English
  and French words, else English. The CV follows it.
- A failure keeps what was read: requirements read and not judged are shown as such, with the
  reason. Asking again is allowed once the reading is done or has stalled (15 minutes).

## Consequences

- An analysis costs up to two model calls, within the daily limit per person; one from the feed
  usually costs none.
- One new per-user table, `cv_postinganalysis`.
