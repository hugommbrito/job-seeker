# 0041. A message is linked and proposed, never applied

2026-12-01. Accepted. Refines the implementation plan, Phase 4, fourth and fifth items.

## Context

The plan links a message to an application by sender domain, company and title similarity with
`pg_trgm`; an ambiguous message is the person's to place, and one with no match proposes a new
card. A proposal inbox and a notification with a deep link show the message's DKIM and DMARC
result. Approval writes the stage change with the email attached; an invitation sets nothing by
itself, because the interview date is a field the person confirms. Project rule 4: an email never
changes a status without approval.

## Decision

- **A proposal for every settled message**: read, too large to read, or not read after its
  attempts ran out. A message still waiting for the model gets none yet.
- **Candidates.** An application counts as the same company when the sender is one of its
  senders (a domain or contact address of the company) or the reading's employer has the same
  normalised name, or a trigram similarity of 0.45 or more. With a role read, the score is the
  mean of the company's and the role's (exact title, or trigram similarity), else the company's
  alone; a closed application scores 0.05 less. The best is linked when it is alone or 0.1 ahead
  of the next; otherwise the five best are offered. No candidate: a new card is proposed with the
  reading's employer and role.
- **What a kind asks for**: application received → Applied; availability request → Recruiter;
  interview invitation and take-home → Interviews; offer → Offer; rejection → closed as Rejected
  on the email's date; other → nothing. A card never moves backwards and a closed card is never
  changed: approving then only attaches the email.
- **Approving** is one transaction: the chosen application (the linked one, another the person
  picks, or a new card with source "email"), the change unless the person unticks it, an
  interview event only on a date the person enters or picks, and the raw message attached as an
  `.eml` document. The timeline's stage and closing events carry `"via": "email"`. Dismissing
  changes nothing. A decided proposal cannot be decided again.
- **Notifications**: none per message while the 90 days are read; one summary when they are,
  with the count waiting; then one per new message that is not read as "other", titled with its
  kind and employer, with the signature line and a link to `/inbox/<id>`.
- **The inbox** lists by status, newest first by the message's date, at most 200, and shows the
  text as text.

## Consequences

- Two messages from the same system with the same subject reach two applications when their
  text names two roles; two applications with the same company and role are left to the person.
- A rejection for an application not on the board becomes, once approved, a closed card with the
  email attached: past applications can be brought in this way.
- `move_to_stage` and `close` take an optional `via`, which no earlier caller passes.
