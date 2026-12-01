# 0035. The first pass filters on a posting's reading once there is one

2026-11-30. Accepted. Changes the first stage of
[ADR 0021](0021-ranking-stages-one-and-two.md) and adds to
[ADR 0022](0022-judging-and-the-score.md) ("the filters run again once the posting has been
read").

## Context

The hard filters ran twice on two sets of facts. The first pass, on every run and for every
posting a person can see, knew only what the source's fields and the rules give. Judging read
the posting, then ran the same filters again with what the reading adds: a level the title does
not name, the days on site, a pay range written in the text. A posting that only the reading
could rule out was ruled out there, before any verdict was paid for.

The first pass of the next run did not know that. It passed the posting again, the posting
came back into the queue at the place its similarity gives it, and judging ruled it out again,
for nothing, from the stored reading. The queue looked at for one run is the day's allowance
left plus twenty. Once that many such postings were ahead of the rest, nothing behind them was
ever judged, and a run reported the same `eliminated` count and `judged: 0` every time.

Found by reading the code, after two runs in a row like that on the deployed instance, and
reproduced in a test. A check on the server later that day found the day's allowance used up,
which explains a run that judges nothing by itself: the instance was not shown to have hit
this fault.

## Decision

- **The first pass uses the reading when one exists** for the posting's present text, exactly
  as judging does (`pipeline.facts_with`). One query loads the readings of everything a person
  can see.
- **A reading is the posting's, not a person's.** It is the shared row of ADR 0022, so a
  posting that one person's judging had read is filtered on that reading for everyone who can
  see it, each against their own filters, and each with the reason stored.
- **A reading of a text since rewritten rules nothing out.** It is matched by the hash of the
  text, as before: the rewritten posting passes on its own fields until it is read again.

## Consequences

- What a reading rules out stays ruled out, leaves the queue, and is listed under **Ruled
  out** with its reason between runs as well as after them.
- A person may see a posting ruled out on a fact that only someone else's judging paid to
  learn. Nothing is hidden by it: an undeterminable fact still never rules anything out.
- No migration. Rows caught in the loop settle at the first run after the deploy.
