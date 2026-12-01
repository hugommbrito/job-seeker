# job-seeker

A self-hosted job-search assistant for Toronto. It collects postings from public
applicant-tracking-system APIs, ranks each one against a user's profile, tracks applications on
a kanban, proposes status changes from application emails, and builds a tailored CV per posting.

Each user's data is isolated from every other user's, and a public guest account can browse a
synthetic demo on the same instance.

## Status

**Phases 0 and 1 are deployed. Phase 2 (evidence, discovery and ranking) is implemented and not
deployed yet.** What exists today:

- **A tracker**: a kanban board and a table of applications, each with its timeline, contacts,
  the documents that were sent, a next action, and Ontario's 45-day decision clock.
- **Capture**: paste a posting or give its address, a model reads it in the background, you
  review every field, and it becomes an application with a frozen copy of the posting. Without
  a model it still works: the fields are typed in.
- **An experience bank**: roles and bullets, each marked as done hands-on, led or supervised,
  typed in or proposed from a CV and reviewed before anything is saved.
- **Discovery**: postings collected from the public job boards of the companies you follow
  (Greenhouse, Lever, Ashby) and from saved searches on Adzuna. No scraping.
- **Ranking**: hard filters that record why they ruled a posting out, a model that gives a
  verdict on each requirement with the posting's own words, and a score computed in code from
  your weights. The feed shows what every score is made of.
- **Calibration**: a screen to label a sample of postings without seeing the ranking's answer,
  and commands that measure the ranking against those labels, with intervals.
- **Notifications**: reminders, a daily digest and an alert for a strong match, in the app and
  on Telegram, email and browser notifications, outside your quiet hours.
- **Import** of past applications from CSV or JSON, a first-run wizard, and a **guest login** to a
  synthetic demo.
- **Application help** (Phase 3, implemented, not deployed yet): a checklist of where your bank
  and the CVs or profiles you read into it disagree on a role; each posting read against your
  bank, with coverage, gaps and the tools it names that your bank does not; a **tailored CV**,
  where the model proposes a rewrite of each chosen bullet and code refuses any line that claims
  more than its bullets (a stronger verb than your involvement, a number, name or skill they do
  not have), you approve each line, and the PDF is checked for two pages and a text layer that
  reads back as printed; a cover letter whose every sentence that says more than your bullets is
  flagged; and a bank of screening answers. English (Canada), or French (Canada) for a posting
  in French.
- **Email reading** (Phase 4, implemented, not deployed yet): connect a Zoho or Gmail mailbox
  with an app password, which is sealed so that only one service, the mail reader, can open it.
  The mailbox is opened read-only and nothing is marked as read; only mail from application
  systems, schedulers and the companies you apply to or follow is fetched. A model reads each
  message into one of seven kinds (received, rejection, invitation, take-home, availability,
  offer, other), quoting the email for every finding, and code links it to the right
  application, or proposes a new card. An **Inbox** shows what each email would change, with the
  provider's DKIM and DMARC result; nothing changes on the board until you approve it, and an
  interview date is only ever the one you enter.

Interview preparation, salary data and the funnel come next. The full design is in [docs/planning](docs/planning/README.md); decisions taken since are
in [docs/adr](docs/adr/README.md).

## How isolation works

This is the part of Phase 0 worth reading the code for.

- **The database enforces it, not the application.** Every per-user table has row-level security
  enabled and forced, with one policy that compares the row's owner with a transaction-local
  setting. The app connects as a role that owns nothing and cannot bypass the policy, so a query
  that forgets its `WHERE` clause returns the caller's rows and nothing else.
  ([`apps/tenancy`](backend/apps/tenancy))
- **One entry point.** `tenant_context(user_id)` is the only code that sets who a block runs as.
  A middleware wraps every signed-in request in it.
- **The tests connect as the app role.** A suite that ran as the table owner would pass without
  ever exercising a policy. The test database is migrated by the owner and then handed to the
  tests as `app`. ([`tests/conftest.py`](backend/tests/conftest.py))
- **A meta-test reads `pg_catalog`.** Every table must be classified as tenant, catalog or
  framework, and every tenant table must really carry the forced policy. A new table cannot ship
  without that decision. The same rules run against a deployed database with `manage.py verify`.
- **A canary suite crawls every route.** One tenant is seeded with unique strings; no response
  to another tenant, to the guest or to an anonymous visitor may contain one. Routes are found
  by walking the URL resolver, so a new route is covered without being listed.
- **The guest is denied by default.** Every route must state whether the demo account may call
  it; an unmarked route fails the build, and gets 403 at run time.
- **The api refuses to start with the wrong credentials.** A superuser, a role with `BYPASSRLS`
  or the schema owner would make every policy silently irrelevant, so the container checks its
  own role before serving.

## Stack

| | |
| --- | --- |
| Backend | Python 3.14, Django 6.1, Django Ninja (Pydantic, OpenAPI), PostgreSQL 18 with pgvector and `pg_trgm` |
| Web | React 19, Vite, TypeScript, Tailwind 4, shadcn/ui, TanStack Query |
| Contract | The API's OpenAPI schema; the web client's types are generated from it and CI fails if they are stale |
| Delivery | One Docker image with a command per service, deployed with Coolify |

## Repository layout

```
backend/           Django project
  config/          settings, URLs, API wiring
  apps/            one Django app per domain: tenancy, accounts, profiles, applications,
                   postings, documents, experience, companies, sources, geo, ranking, llm,
                   notifications, demo, operations
  tests/           pytest suite; runs against a real Postgres as the app role
web/               React client
infra/             Dockerfile, compose files, Postgres bootstrap script, the model gateway
demo/              the synthetic persona the guest sees
evals/             made-up evaluation sets; a real one is a person's data and never committed
scripts/           hygiene checks, smoke test, restore drill
docs/planning/     the design and the decision log
docs/adr/          later decisions
docs/operations/   deploy runbook, restore drill log
private/           git-ignored: personal data never enters the repository
```

## Running it locally

Needs Docker, [uv](https://docs.astral.sh/uv/), and Node 24 with corepack enabled
(`corepack enable`).

```sh
make setup      # git hooks, .env from .env.example, dependencies
make db-up      # Postgres (roles and extensions created on first start) and Redis
make migrate    # as the schema owner
make user EMAIL=you@example.org ROLE=owner

make run        # API on http://127.0.0.1:8000
make worker     # background tasks; `make beat` runs the schedule
make web        # web client on http://localhost:5173
```

`make help` lists every command.

## Checks

```sh
make check      # lint, types, both test suites, generated API types, production build
make hygiene    # full git history: personal data, stray documents, personal commit emails
make image      # build the production image
make pdf-check  # build it, then lay out a made-up CV in it and check the PDF
```

The PDF renderer needs Pango, which the image and CI install. Without it locally, the few tests
that lay out a real PDF are skipped and say why; `make pdf-check` runs the image's own check.

CI runs the same checks on every push. It holds no secrets.

## Personal data stays out of git

The app handles CVs and application emails, and this repository is public. Three guards keep
them apart, all in [`scripts/hygiene.py`](scripts/hygiene.py): a private denylist of names and
companies checked against file contents, file names and commit messages; a refusal of `.pdf`,
`.eml` and `.html` files outside a short allowlist; and a check that commit emails are no-reply
addresses. Git hooks run them before every commit, and CI runs the last two over the full
history. Fixtures are synthetic and use placeholder companies.

## Deploying

See the [deploy runbook](docs/operations/deploy.md).

## Data from others

Transit stops, and the coordinates of offices when a geocoder is switched on, come from
[OpenStreetMap](https://www.openstreetmap.org/copyright): © OpenStreetMap contributors, under
the Open Database License. Postings found by a saved search come from the
[Adzuna](https://www.adzuna.ca) API and are labelled as such wherever they are shown.

## Licence

[MIT](LICENSE).
