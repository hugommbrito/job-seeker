# 0043. The acceptance replays a set in a clean account

2026-12-01. Accepted. Refines the implementation plan, Phase 4, acceptance.

## Context

The plan's acceptance for Phase 4: `manage.py mail_replay` loads private fixtures into a clean
tenant and yields the expected proposals, including two messages with the same subject and sender
that differ only by the role named in the body; synthetic fixtures cover every class in the
public tests. Real emails are personal data (rule 1), may be saved without their headers, and
the server has none of them. A replay that reads with the real model makes network calls, which
a tenant context must not contain, so it cannot run inside one transaction that is rolled back.

## Decision

- **A set** is one JSON file: the applications to start from (with contacts, which is how a
  company in no catalog gets its domain on the list) and, per message, its sender, subject, date
  and body as text, HTML or a whole `.eml` in base64, what should come of it (let in or kept
  out, the kind, the application or none, the link), and optionally the answer a faithful model
  gives. Everything inline, so a set travels over standard input.
- **A clean tenant** is a new member account with an unusable password and an address under
  `replay.invalid`. The replay creates the applications, admits each message through the same
  sender list as the mail reader (no mail server is involved), reads it with the real gateway or
  the scripted answer, makes the proposals, compares, and then deletes every row the account
  owned and the account itself, inside its own tenant context. `--keep` keeps it to look at.
  Shared rows are never created.
- **Scripted answers** go through the same `run_task` as real ones, by an explicit `gateway`
  argument; nothing global is replaced. `--ask-model` ignores them and asks the model.
- **Without `--run`** nothing is created or sent; the plan says how many calls it would make.
- **Output** is each message's key and what came of it (kind, application key, link), and why a
  message did not match. Never its text.
- **Sets**: `evals/mail/synthetic-v1.json` is made up, covers every kind, the same-subject pair, an
  application made elsewhere and a message the list keeps out, and is replayed in a test with its
  answers. A real set lives in `private/mail/`.

## Consequences

- The acceptance is re-runnable on the deployed instance without touching anyone's data: the
  temporary account exists for the length of the run.
- The model calls of a real replay are deleted with the account; their cost stays in the
  gateway's own spend log.
- A message saved without headers becomes a set entry with its sender, subject and date typed
  in; what the provider recorded about its signatures is not in it, and the replay does not check
  that part.
