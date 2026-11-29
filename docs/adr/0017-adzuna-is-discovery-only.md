# 0017. Adzuna finds postings and does not get them judged; what it estimates is not a fact

2026-11-29. Accepted. Settles the Adzuna row of the implementation plan, section 6 ("check rate
limits, attribution terms and whether descriptions are truncated"), and how `saved_searches`
and duplicate linking in sections 4 and 7 are built.

## Context

The plan left three things to be checked against Adzuna's documentation and terms, which were
read on 2026-11-29 (developer.adzuna.com, the search guide and the terms of service). The API
needs a registered key, so nothing was called.

- The description in a search result is a snippet. The documentation says so.
- No rate limit is published; the terms say the limits are shown in the account, and that the
  free plan is for evaluating the API. A personal job search is among the permitted uses.
- Each advert shown must be labelled "Adzuna" with a link to its site, and Adzuna named as the
  source of the data.
- A result's salary may be Adzuna's own estimate, marked `salary_is_predicted`.

## Decision

- **Discovery only.** A posting from Adzuna is stored with `description_is_snippet` set. It can
  be found, filtered and shown; it is not sent to be judged, because a verdict on the first
  lines of a posting would be a verdict on something else. The whole text comes from the
  employer's own board when the same job is there, or from a paste.
- **An estimate is not stored as a salary.** Only a salary the result does not mark as
  predicted becomes the posting's salary. An unknown salary never eliminates a posting
  (project rule 2); an estimated one stored as fact would.
- **A saved search is per-user, and its words stay there.** The run recorded in the shared
  `source_runs` table names the source and counts, never the question. The postings that come
  back are shared; a per-user match row says who may see each.
- **A ceiling of our own**: 60 requests a day and two pages per search, each search once a day,
  ten searches per person. The guest's searches are never run.
- **A posting no search has returned for seven days is closed**, and only while the source has
  answered within the last day. A search is not a complete list, so one day's absence means
  nothing.
- **The same job is linked, not merged.** An Adzuna posting whose employer's name equals a
  catalog company's, legal form aside, is attached to that company; if its title equals that
  of exactly one open posting on the company's board, it points at it with `canonical_posting`.
  Two candidates are told apart by the place, or the posting is left unlinked. Every match is
  exact after normalising: a wrong link would hide a real posting.

## Consequences

- The feed must label Adzuna's postings as the terms ask. The saved-searches page already
  names the source.
- A posting found only through Adzuna has no fit verdict until its text is pasted.
- The terms describe the free plan as for evaluation and reserve other uses to an agreement.
  Whether a household's daily job search fits is the account holder's reading to make; the
  runbook says to read the terms when registering.
- Results arrive at most a day late, and at most a hundred per search per day.
