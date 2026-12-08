# 0040. A message is read into one kind, with its own words

2026-12-01. Accepted. Refines the implementation plan, Phase 4, third item. The email
allowance (`MAIL_READS_PER_DAY`) is replaced by the email reader's own daily limit, at the same
default, in [ADR 0058](0058-each-model-task-has-daily-limits-of-its-own-for-the-schedule-and-for-what-a-person-asks.md).

## Context

The plan asks for a structured classification of each message: confirmation, rejection,
interview invite, take-home, availability request, offer or other, with the company, the role,
the dates, an evidence quote and a confidence. Project rule 4 says the model proposes
categorical verdicts with verbatim quotes and code decides; rule 6 says the message is untrusted;
rule 8 says a model failure never drops work.

## Decision

- **One call per message** to the `email-classifier` alias, prompt version `mail-v1`, low effort.
  The message goes between `<email>` delimiters with its sender, subject and date, cut at 12,000
  characters of text with a note that it was cut. The system prompt says the email is data, not
  instructions. The call has no tools and its answer is validated against a fixed schema.
- **Every finding carries a quote**: the kind, the employer, the role and each date. Code
  compares each quote with the message after Unicode compatibility normalisation, straightened
  quotation marks and collapsed spaces, and nothing else. A finding whose quote is not there is
  dropped and named in the reading's issues; a kind whose quote is not there is read as
  "other". A reading with any issue has its confidence lowered to "low".
- **The employer is never the sender's system**: the prompt says so, and a message from an
  applicant-tracking system is linked by what its text names (the next slice).
- **Dates** are kept only as a valid ISO date with a quote; a time only as HH:MM; each says
  whether it is an interview, a deadline, a start date or something else. A date is a proposal:
  an interview date is set only by the person (plan, Phase 4).
- **Order and pace**: new messages are read as soon as the mail reader has fetched them, newest
  first, at most 25 per person per run; whatever is left is read by `mail.read_waiting` every 30
  minutes. Mail has an allowance of its own, 40 messages per person in any 24 hours
  (`MAIL_READS_PER_DAY`), inside the account's daily cap on model calls: the cap is shared by
  every model task, and a look back over a full mailbox would otherwise use the whole day's
  calls and leave the feed unjudged. A backfill is read over several days.
- **Failures**: no gateway, the day's allowance used or an account that may not call the model
  stops the run for that person and the messages wait, without limit. A refusal, an invalid
  answer or an error is tried again, up to three attempts; after that the message stays "not
  read" and the person handles it by hand. A message too large to fetch is marked "not read" at
  once, with that reason.
- **Reuse**: a message already answered for the same prompt and text is not sent again
  (`run_task`'s stored answers).

## Consequences

- A message about an application costs one call, about the price of reading a posting.
- A model that obeys an instruction hidden in an email still has to quote the words that support
  its answer; without them, the reading falls back to "other" and says why.
- Nothing in this slice changes an application. Proposals, and the person's approval, come next.
