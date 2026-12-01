# 0038. Mailbox passwords are sealed for the mail reader alone

2026-12-01. Accepted. Refines the implementation plan, Phase 4, first item, and adds to
[ADR 0013](0013-worker-secrets-are-coolify-variables.md).

## Context

Phase 4 reads a person's mailbox over IMAP with an app password, which by itself opens the whole
mailbox: read, send, delete. The plan asks that the mailbox be selected read-only and read with
peek, that the password be sealed with a libsodium sealed box of which the api holds only the
public key, that the worker connect only to hosts on a hard-coded list and only with values
from the sealed blob, and that the password never enter a task payload. It also asks to confirm
that Gmail still accepts app passwords, with Gmail's API under a read-only OAuth scope as the
fallback.

Three facts of this deployment shape how. Coolify gives every variable of a compose application
to every service (ADRs 0004 and 0013), so a private key set as a variable would reach the api.
The worker holds the gateway key and the bot token already. And the runbook finds containers
with `docker ps -qf name=worker-`, a substring of Coolify's `<service>-<id>` container names.

The providers to support are Zoho Mail and Gmail (decision log, item 20).

## Decision

- **A service of its own, `mail-reader`.** It takes only the `mail` queue, one task at a time.
  Tasks that open a mailbox are named `mailbox.*` and routed there; reading a message with the
  model and linking it are `mail.*` and stay on the worker, which has the gateway key and not
  this one. The name is not `mail-worker` because `name=worker-` would then match two
  containers and every command in the runbook that uses it would fail; a test checks that each
  name the runbook looks up matches one service.
- **The private key is a file**, `/data/job-seeker/mail-key/private_key` on the server, made
  there with `openssl rand -base64 32` and never printed. The directory is mounted read-only into
  `mail-reader` alone, as the schema owner's DSN is into `migrate`. The public half is the
  variable `MAIL_SEAL_PUBLIC_KEY`, printed by `manage.py mail_key` inside the mail reader.
- **Checks at start.** Any service with `MAIL_SEAL_PRIVATE_KEY` as a variable refuses to start
  (`mail.E001`), as does any service but the mail reader with the key file (`mail.E002`). The
  mail reader refuses a key that is not 32 bytes of base64 (`mail.E003`) and a public key that is
  not its own key's half (`mail.E004`).
- **What is sealed** is the whole login: host, port, user name and password. The api seals it in
  the request and keeps nothing else; the row holds the provider and address for display. Task
  arguments are the user's id and the account's id.
- **The hosts** are `imappro.zoho.com` (a paid Zoho organisation on its own domain),
  `imap.zoho.com` (a personal or free Zoho account) and `imap.gmail.com`, each as its provider's
  help pages give it, on port 993 with TLS from the first byte and the default certificate and
  host name checks. Zoho's other data centres have other host names that Zoho's public pages do
  not list; one is added, with a test, when someone needs it.
- **Gmail keeps app passwords.** Google's help page on 2026-12-01 still describes them for an
  account with 2-Step Verification, with no end date; work, school and Advanced Protection
  accounts may not have them. The OAuth fallback is not built.
- **The reader** (`apps.mail.reader`) can log in, EXAMINE a folder, SEARCH, FETCH with
  `BODY.PEEK` and log out, and has no other server command. A test reads its source to keep it
  that way. A failure is stored as a short code with a sentence for the person; the server's own
  text, which can quote the login, is never kept. After a refused password the account is tried
  again only after twelve hours, so the app does not get the account locked.

## Consequences

- One more file managed by hand on the server, and one more Celery process (about the memory
  of the worker).
- The api cannot read a mailbox even if it is compromised: it can only seal. The mail reader can,
  as it must to log in; it is the one place to protect, and it faces nothing but the broker, the
  database and the three mail hosts.
- Losing or replacing the key means every mailbox has to be given its app password again. The
  account says so (`does_not_open`).
- The connection form states that an app password gives full access to the mailbox and that the
  app only reads it.
