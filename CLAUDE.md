# job-seeker

A self-hosted job-search assistant. Django API in `backend/`, React client in `web/`. The design
is in `docs/planning/02-implementation-plan.md`; read the section for the phase you are working
on before writing code. Later decisions are in `docs/adr/`.

## Project rules

These apply to every phase. They come from the implementation plan, section 2.

1. **No personal data in git, ever.** Real CVs, emails, labels, eval output and private context
   live in `private/` (git-ignored). Fixtures are synthetic and use placeholder companies.
   Screenshots come only from the demo tenant. Public docs, test names, ADRs and commit messages
   never refer to a real person's job search.
2. **Nothing is discarded silently.** Every eliminated posting records a machine-readable
   reason. An undeterminable fact is tri-state (`unknown`) and never eliminates.
3. **No `if user_id == ...`.** Anything that differs between users is a database row validated
   by Pydantic on read. No profile is defined in code.
4. **The model proposes, code decides, a person confirms.** The model returns categorical
   verdicts with verbatim quotes; the score is computed in code from profile weights. An email
   never changes a status without approval.
5. **No invented experience.** Every generated CV bullet cites its source bullets and inherits
   the lowest evidence level among them (`hands_on`, `led`, `supervised`).
6. **Posting and email text is untrusted data** in every sink, not only prompts: model calls
   over it have no tools and schema-validated output; the UI renders it as text; outbound
   fetches are guarded.
7. **Official public APIs only.** No scraping of LinkedIn or Indeed. Identifiable User-Agent, a
   measured gap per source, an immediate pause on 429 or 403, no CAPTCHA or login workarounds.
8. **A model failure never drops work.** No key, an error or a refusal leaves the item marked as
   not evaluated.
9. **English everywhere:** code, comments, docs, UI, commits. Commits read "Do X, because Y".
   Comments explain why.

## Before you commit

- The git hooks (`make setup` enables them) refuse personal data, saved documents and personal
  commit emails. Never bypass them with `--no-verify`; if a hook fires, the content is the
  problem. Hook output never echoes what matched, so read the file it names.
- `private/` holds the owner's context and seed documents. Read it when a task needs it; never
  copy from it into anything tracked, including test names and commit messages.
- Record a decision that changes or adds to the plan as a short ADR in `docs/adr/`. Do not edit
  `docs/planning/`.

## Commands

`make help` lists them. The ones you need most:

```sh
make db-up && make migrate   # local Postgres and Redis, then migrations as the schema owner
make worker / make beat      # Celery worker and scheduler (tests run tasks in-process)
make test                    # backend (pytest) and web (vitest)
make check                   # everything CI runs
make api-types               # after any change to an API route or schema
make pdf-check               # after any change to the CV or letter templates or the renderer
```

Backend commands read `.env` through `uv run --env-file`. Run pytest from `backend/` with
`uv run --env-file ../.env pytest`. pnpm is pinned in `web/package.json`; use `corepack pnpm`.

## Tenancy: the rules the tests enforce

Every table is tenant, catalog or framework. The meta-test fails on a table that is none.

**Adding a per-user table**

1. Inherit `apps.tenancy.models.TenantModel` (it adds the `user` foreign key).
2. In the migration that creates the table, add `sql.enable_tenant_rls("<table>")` from
   `apps.tenancy.sql` and depend on `("tenancy", "0001_grants")`.
3. If it references another tenant table, also add `sql.same_tenant_foreign_key(...)` (and
   `sql.tenant_key(<parent>)` in the parent's migration), so a row can only point at a row of
   the same user. The meta-test names a reference that lacks it (ADR 0006).
4. Register a canary seeder in `backend/tests/canaries.py`.

**Adding a shared table**: inherit `CatalogModel`. It must not have a user column.

**Acting as a user outside a request** (tasks, management commands): wrap the work in
`tenant_context(user_id)`. It is a database transaction, so do no network I/O inside it. It
cannot be nested for a different user.

**Adding a route**: mark the view `@demo_readable` or `@demo_denied` (`apps.accounts.demo`),
below the route decorator. An unmarked route fails `test_route_classification`. A path parameter
must name its model in `PARAMETERS` in `backend/tests/routes.py`, so the isolation suite can call
the route with every tenant's ids. Then run `make api-types`, and stage the two generated files
before `make check`, which fails while they differ from the index.

**Tests run as the `app` role**, the one row-level security binds. Do not change the suite to
connect as the owner to make something pass; a test that needs the owner is testing the wrong
thing. Raw SQL in a test that expects a refusal must match Postgres's message, not just "any
database error".

## Conventions

- Python: ruff (lint and format) and mypy in strict mode. Tests are not type-checked.
- Settings come from the environment (`backend/config/settings.py`); `NAME_FILE` reads a secret
  from a file. Tests use `config.settings_test`, which pins the values that change behaviour.
- The web client talks to the API only through `web/src/api/client.ts`. Only a 401 ends the
  session on the client; a 403 does not.
- `web/src/components/ui/` is generated by the shadcn CLI; add components with
  `corepack pnpm dlx shadcn@latest add <name>` and leave them as generated.
- Do not log email addresses, request bodies or posting text.
- Nothing in a test reaches the network: the model gateway, the embedder, the Telegram bot, the
  mailer, the push sender and the IMAP server (`FakeImapServer`, installed as
  `apps.mail.reader.IMAP_CLASS`) have fakes in `backend/tests/fakes.py`, and HTTP clients take a
  mock transport. Commands that make real
  calls (`llm_spike`) are run by hand, never in CI.
- Only the worker calls outside services. Their secrets are Coolify variables, which every
  service receives (ADR 0013); the Anthropic key itself stays in the gateway's own resource.
  The one exception is the mail servers: only `mail-reader` talks to them, and only it has the
  key that opens a mailbox password, as a mounted file, never a variable (ADR 0038).
- A task that opens a mailbox is named `mailbox.*`, which routes it to the mail reader's queue;
  everything after the fetch is `mail.*` on the worker. `apps.mail.reader` only logs in,
  EXAMINEs, SEARCHes, FETCHes with `BODY.PEEK` and logs out, and a test reads its source to keep
  it that way. An email changes nothing on the board until its proposal is approved (ADR 0041).
- A shared row that per-user rows point at (a company, a posting) is never deleted: it is
  switched off or closed. The app sees one person's rows and the database refuses the delete
  on the next person's (ADR 0023).
- A variable added to the compose file needs code that reads it and a row in a table of the
  runbook; `tests/test_deployment_files.py` compares the three.
- A scheduled task with an interval of six hours or more names a time of day (`at`, ADR 0027).
- The evaluation commands (`eval_ranking`, `eval_extraction`, `eval_rewriting`) make real, paid
  calls with `--run` and print a plan without it. They are run by hand, never in CI, and a real
  set of labels lives in `private/evals/`, never in `evals/` (ADR 0024). `mail_replay` works the
  same way; a real set of emails lives in `private/mail/` (ADR 0043).
- A generated CV line stands only if `apps.cv.claims.check_line` finds no problem, and the
  database refuses a "rewrite" decision on a line with one (ADR 0032). Never relax a check to
  let a line through: a true line the lists refuse gets its verb added to the list, with a test.
- WeasyPrint is imported only when a PDF is made, and only the worker renders. Its templates
  keep the text layer honest (no generated content, floats or text transforms); tests that lay
  out a real PDF skip without Pango and run in CI and in the image (ADR 0029).
