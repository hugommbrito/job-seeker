# 0037. A company shown again has its postings back at once, with the scores they had

2026-12-01. Accepted. Changes "Showing the company again takes effect at the next run" in
[ADR 0023](0023-the-feed-and-what-a-person-can-do-with-a-posting.md) and adds to
[ADR 0022](0022-judging-and-the-score.md).

## Context

Hiding a company ruled its postings out at once. Showing it again did nothing until the next
ranking run, up to half an hour later, and that run gave back less than hiding took. A run
takes the score off a posting that is ruled out, so one that had been judged came back with
none, in the queue, to be judged a second time. Where the stored call could be reused the
second verdict cost no money, but it used a turn of the day's allowance and waited behind
everything closer to a track. Seen on the deployed instance: seven of the twenty postings
judged in a day lost their score to a hidden company. A company hidden by mistake could not
really be put back.

The list of hidden companies was also the last thing on the feed, under every posting of the
view. Under a hundred rows of **Ruled out**, nobody reaches it.

## Decision

- **Showing a company again filters its postings again in the same request**, on the facts
  the first pass would use ([ADR 0035](0035-the-first-pass-filters-on-a-postings-reading-once-there-is-one.md)).
  A posting that another filter now rules out says that filter; a posting of a company still
  hidden stays hidden.
- **A posting that passes gets the score its stored verdicts make**, when they were made at
  the current prompt version and the posting's present text has a reading. No model is asked
  and no turn of the allowance is used. The score is computed from today's weights, as
  `rank_stored` computes it: the one the posting would have had, had it never been hidden.
- **A posting that had not been judged goes back to waiting**, at the place its similarity
  gives it.
- **The list is at the top of Ruled out**, beside the postings it explains, and only there.

## Consequences

- One press undoes a hide, whenever it is noticed.
- A verdict older than the person's latest evidence comes back as it was, as the verdict of a
  posting that was never hidden stays as it was.
- With stored weights the scorer does not know, the company stops being hidden and its
  postings wait, like everything else, until the settings are fixed.
- No migration.
