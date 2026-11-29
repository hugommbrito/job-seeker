# 0019. Capture from an address: three kinds of address, and a fetch that cannot be turned inward

2026-11-29. Accepted. Builds the half of "Capture: paste text or a URL" that
[ADR 0011](0011-url-capture-and-admin-move-to-phase-2.md) moved to Phase 2, as the
implementation plan, section 3.5, sets it out.

## Context

An address a person types is untrusted input that makes the worker send a request, and the
worker shares a network with the database, the broker, the model gateway and Coolify itself.
The plan asks that such an address "must be https, resolve to a public address, and is
re-checked after every redirect". Checking a name and then connecting to the name again leaves
a gap: the name can answer "public" to the check and "internal" to the connection.

## Decision

- **Three kinds of address.** One on Greenhouse, Lever or Ashby is resolved through that
  system's API by the connector, paced by the source's breaker. One on LinkedIn or Indeed is
  refused before any request, with the instruction to paste. A board's address without a
  posting is refused too, with a pointer to the Companies page. Anything else goes to the
  guarded fetch.
- **The guarded fetch connects to the address it checked.** It resolves the name itself,
  requires every address the name resolves to to be on the public internet, and then connects
  to that address, presenting the name for the certificate. A redirect is a new address and
  goes through the same checks, three at most. Only https on the default port; no credentials
  in the address; one attempt; three megabytes; HTML or plain text only. A 401, 403 or 429 is
  an answer, not something to work around.
- **The api makes no request.** It refuses what can be refused from the address alone and
  queues the rest; the worker fetches. The guest is refused at the route and again in the task.
- **A page's own structured data is its statement.** When a page describes its posting with
  schema.org's `JobPosting`, the title, employer, street address, salary and closing date are
  taken from there. Without it, the page's text is all there is. A page that shows nothing
  without running scripts is reported as unreadable: no browser is installed anywhere.
- **What the source states wins over what was read from the text**, for a capture from an
  address as for a collected posting. Where the two disagree the field is listed under
  "conflicts" on the proposal and shown on the review screen: flagged, not resolved in silence.
- **Nothing a person captures reaches a shared table.** A capture's request to a board is
  paced like any other but is not recorded in `source_runs`, which would name the board.

## Consequences

- Sites that render in the browser cannot be captured from their address; their text is pasted.
- Greenhouse's single-posting answer brings its pay range, closing date and AI-screening notice.
  Several pay ranges on one posting are not reduced to one: the text says which applies.
- A page longer than a posting can be (50,000 characters of text) is refused whole, not cut.
- The pinned connection relies on the HTTP library honouring a server name given separately
  from the address. That was read in its source and is covered by a test of what is sent, not
  by a test against a real server; the runbook's check with an internal name is the live one.
