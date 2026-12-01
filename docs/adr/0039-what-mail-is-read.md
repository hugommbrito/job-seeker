# 0039. What mail is read: the sender list and the fetch

2026-12-01. Accepted. Refines the implementation plan, Phase 4, second and last items.

## Context

The plan filters on the server by sender and date: the application-tracking and scheduling
domains shipped in the repository, plus the company domains of the person's applications and
watchlist, subdomains included; and it backfills 90 days on connection, idempotent on
Message-ID. It leaves open which systems are shipped, where a company's domains come from, what
to do with a recruiter who writes from a free mail address, and how a fetch that may take longer
than a task is allowed to run is split.

IMAP's SEARCH FROM matches a substring of the From header, so the server's answer for
`example.com` includes `notexample.com`.

## Decision

- **Shipped senders** (`apps/mail/senders.py`): 24 domains of applicant-tracking systems, four
  of interview schedulers, seven of test and recorded-interview sites, and one address each from
  two job boards
  that confirms an application sent through it (`jobs-noreply@linkedin.com`,
  `indeedapply@indeed.com`): the board's other mail is not read. Reading these is reading the
  person's own mailbox; no board is called.
- **A company's domains** are the catalog's `email_domains` and the host of its site (without
  `www.`), for a company the person follows, applied to through the feed, or applied to under a
  name that matches exactly one company in the catalog (the same normalisation the sources use).
  The domain of every contact recorded on an application is added too.
- **Free mail providers** (Gmail, Outlook, Yahoo, iCloud, Proton, Zoho and others) are never a
  domain on the list. A contact writing from one adds that one address.
- **Every run searches the whole window**: the last 90 days from the senders on the list. So
  the first runs are the backfill, and a sender added later (a new application, a company
  followed) has its last 90 days read on the next run without a separate backfill. A message is
  stored once per person, by Message-ID, or by a digest of its sender, subject and date when it
  has none; a UID already stored, or already looked at and left, is not fetched again.
- **The sender is checked again exactly** after the headers are fetched, against the address in
  the From header: a domain admits itself and its subdomains, an address only itself.
- **A run** fetches at most 100 bodies and stops after 150 seconds, under the task's limit; the
  next run, 15 minutes later, goes on. The account says when the 90 days have been read.
- **A message over 10 MB** (the documents' limit) is stored with its headers only, marked as too
  large, and its body is never fetched: listed, not dropped.
- **What is kept**: the sender, the subject, the date, the plain-text part (or the HTML part
  reduced to text, without links, images or attachments being fetched), at most 50,000
  characters, and the raw message, to attach to an application when a change is approved.
- **Genuineness** is the topmost Authentication-Results header, the one the person's provider
  adds on arrival: who checked, and the DKIM, SPF and DMARC results. A lower one may have been
  written by the sender and is ignored.

## Consequences

- A company that is in no list is not read until its domain is known. The runbook says how to
  add one (11.3), and the opt-in pass of the plan suggests senders for the person to approve.
- Mail from a shipped system is read for every employer that uses it, including employers the
  person never applied to through the app. Linking (a later slice) decides what each is about.
- The search is repeated every 15 minutes over 90 days, about three SEARCH commands per folder
  for the shipped list alone. That is cheap for the server; fetching is what costs, and it
  happens once per message.
