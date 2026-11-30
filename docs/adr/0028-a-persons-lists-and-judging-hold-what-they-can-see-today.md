# 0028. A person's lists and the judging hold only what they can see today

2026-11-29. Accepted. Adds to
[ADR 0022](0022-judging-and-the-score.md) ("The pool and the allowance") and
[ADR 0023](0023-the-feed-and-what-a-person-can-do-with-a-posting.md).

## Context

A posting reaches a person because they follow its company or because one of their saved
searches found it. The ranking writes one row per person and posting, and nothing took that row
back when the reason went away: the company unfollowed, the search deleted, the posting later
found to repeat another. Read from the code after the first evening on the deployed instance:
such a row stayed in the feed for as long as the posting was open, and stayed in the queue for
judging, where its turn costs two model calls.

A second thing seen that evening: postings set aside while a person had no active track kept
the reason "no tracks" after a track existed, until each was judged, which at twenty a day can
be days.

## Decision

- **What a person can see today is decided when it is read**, by one filter
  (`pipeline.within_reach`): the posting's company is followed, or a saved search of theirs
  found it, and it is not a repeat of another. The feed's lists, the digest and the queue for
  judging all apply it.
- **The row is kept.** Nothing is deleted when a company is unfollowed: the verdict, the score
  and the person's own thumb stay, and following the company again brings the posting back as
  it was, without being judged a second time.
- **A posting opened by its own address still opens**, and the labels and `rank_stored` are
  untouched: they are about what was judged, not about what is listed.
- **"No tracks" is cleared when judging next runs with a track.** It was a statement about the
  person, and stopped being true.

## Consequences

- Unfollowing is immediate in the feed and costs nothing later.
- A posting saved to the board is an application by then and is not affected.
- The number of rows per person only grows while postings stay open; closed postings were
  already left out everywhere.
