# 0042. Other senders are suggested by rules, and read once approved

2026-12-01. Accepted. Refines the implementation plan, Phase 4, second item.

## Context

The plan's sender list misses whoever is on no list: an agency, a company that is not in the
catalog, a recruiter writing from a personal address. It asks for an opt-in, rules-only pass over
headers that surfaces "possibly related" senders for the person to approve, with no model.

## Decision

- **Opt-in per mailbox**, off by default, with the form saying what it reads.
- **What it reads**: the From and Subject lines of the folder's messages of the last 90 days,
  the newest 2,000 at most, through the same read-only session as the fetch; never a body. Each
  folder remembers the highest UID it looked at, so a later run reads only what is new.
- **The rules**: a subject with words about an application in English or French ("application",
  "interview", "candidate", "candidature", "entrevue", "recruiting", "offer letter", "next steps",
  "position", "poste" and a few more), or a sender whose address or name has a word such as
  "careers", "jobs", "talent", "recruiting", "hiring", "hr". A sender already on the list, and
  the mailbox's own address and domain, are skipped.
- **What is kept**: only the senders that match, as a domain, or as one address on a free mail
  provider; how many messages matched; up to three of their subjects. A header that matches
  nothing is dropped where it was read.
- **The person decides**: "Read its mail" adds it to the list with the reason "approved" and its
  last 90 days are read on the next run; "Not about jobs" keeps it from being suggested again; an
  approved one can be stopped. A sender can also be added by hand, as a domain or an address; a
  free mail provider's domain is refused, so that one recruiter does not open everyone's mail.

## Consequences

- With the pass on, the app sees who writes to the person and about what, for every message of
  the window. That is what the opt-in and the form's sentence are for; nothing of a message that
  matches no rule is stored.
- The rules will suggest some newsletters and miss some employers; the person's decision is the
  filter, and adding by hand covers what the rules miss.
