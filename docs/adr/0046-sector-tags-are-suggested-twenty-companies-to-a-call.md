# 0046. Sector tags are suggested twenty companies to a call, and kept only on a quote

2026-12-02. Accepted. Adds to [ADR 0045](0045-a-persons-own-focus-and-tags-on-a-company.md).

## Context

A person tags the companies they follow by sector (ADR 0045), and companies followed for them
automatically (ADR 0047) arrive with no tag at all. The owner asked for the model to suggest
tags, without a call per company, and not necessarily at once: once or twice a day for the
companies still uncategorised.

## Decision

- **Uncategorised** is a followed company with no tag of the person's, none in the catalog,
  and no suggestion waiting. Only these are asked about.
- **One call takes up to twenty companies.** A call waits until twenty are waiting or the
  first has waited twelve hours, so a day of new follows is asked about in one or two calls. An
  hourly task asks only which people have such a call due; most runs make none.
- **The model is shown each company's name, the titles of up to five open postings and the
  first 700 characters of one description**, whole descriptions before an aggregator's
  snippet. A company with nothing open waits until its board has something to read.
- **The person's own words steer it**: the fields they prefer and the tags they and the catalog
  already use are listed in the prompt, so suggestions group with what is there.
- **Code keeps a company's tags only when its quote is in that company's postings** (not in
  its name, not in another company's), at most three, each a valid tag. The rest of the answer
  is dropped without a word to the model.
- **A suggestion is never counted** until the person accepts or edits it; saving tags settles
  it. A tag the person saved while the call was out wins over the answer.
- **Failures.** An error, a missing gateway or a spent allowance leaves the companies waiting
  for the next run. A refusal or an unusable answer marks them asked, like a company the model
  could not place; both are asked again after thirty days.
- **The task uses the extractor's alias** at low effort, with an entry of its own
  (`company-tagger`), and counts against the person's daily call limit.

## Consequences

- A person who follows many companies at once has them tagged within a day, at one call per
  twenty.
- The quote check rejects a correct tag whose quote was paraphrased. The company is asked about
  again after thirty days, or tagged by hand.
