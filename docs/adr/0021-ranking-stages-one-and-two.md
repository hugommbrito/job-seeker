# 0021. Ranking's first two stages: reasons on record, and embeddings that only order a queue

2026-11-29. Accepted, with the embedding model taken without the owner's answer and reversible.
Builds stages 1 and 2 of the implementation plan, section 5.1, adds `profiles.soft` as
[ADR 0009](0009-first-run-wizard-scope.md) deferred it, and settles "embedding model" in
section 10.

## Context

The plan fixes the stages and leaves open the embedding model, where the rule-derived facts
come from, how a track's own filters combine with the profile's, and what happens when there
is no embedder.

## Decision

- **A score row exists for every posting a person can see**, ruled out or not. One that was
  ruled out stores each reason with the values that decided it; a fact a filter needed and the
  posting did not state is stored as a review and never rules anything out.
- **A person's postings** are the open ones of the companies they follow and of their saved
  searches. A posting that repeats another through a second source is left out; the original is
  ranked.
- **Rules read only what is plain.** A level is read from a title only when the title names
  one. A pay range is read from text only as a range with a currency sign, and only when its
  size or its unit says what period it is for. An aggregator's snippet is not read for a salary.
  Structured fields from the source come first.
- **Pay is compared like with like.** A posting is ruled out on salary only when the top of its
  range, as a year's pay in the floor's own currency, is under the floor. Another currency, no
  currency or no period is a review.
- **A posting is ruled out only when every active track rules it out**, since a track may have
  filters of its own, and it is then compared only with the tracks that kept it.
- **`profiles.soft`** holds the weights, the commute settings, a salary target, preferred
  fields, languages, extra skills and the number judged a day. All of it has defaults, so a
  profile older than the ranking reads as the defaults without being touched. A weight under a
  name the scorer does not know is refused when saved; one found in a stored row stops that
  person's ranking with a log line, instead of being replaced by a default.
- **Embeddings: `text-embedding-3-large` at 1536 dimensions**, through the gateway's `embedder`
  alias with the OpenAI SDK. Postings come in English and French, the cost at this volume is
  under a dollar, and it follows decision 13: the better model first, a cheaper one when the
  eval says so. The size is asked for explicitly and each row records its model and size.
- **A posting's vector is shared and made once**, and again only when its text changes. A
  track's vector is made from its titles, its summary and the bank's bullets that count toward
  it, and again when any of those change.
- **Embeddings have their own allowance**: 5,000 texts a person a day, separate from the cap on
  model calls, and every request is recorded in `llm_calls` with its tokens and cost.
- **Off until configured.** With `EMBEDDINGS_ENABLED` unset, or after a failed request, the
  ranking stops after the filters. Nothing is lost and nothing is ruled out by similarity.
  (Since [ADR 0022](0022-judging-and-the-score.md) what passed the filters is judged all the
  same, in the order it was found; only the ordering by closeness is skipped.)

## Consequences

- A new gateway alias needs its three things done on the server (runbook 9.8): the alias, the
  provider key in the gateway's resource, and the worker's key allowed to call it.
- Similarity only decides which postings are judged first. A low similarity hides nothing; the
  feed still lists the posting.
- Changing the embedding model or size means embedding everything again: the old rows are
  recognised by their size and replaced as postings are next ranked.
- The first deploy carries a migration that adds columns to two live tables and needs the
  `vector` extension, which the bootstrap script installs.
- Since [ADR 0035](0035-the-first-pass-filters-on-a-postings-reading-once-there-is-one.md),
  the first stage also filters on a posting's reading once judging has had it read.
