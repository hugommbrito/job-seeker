# Architecture decision records

Decisions taken after the [planning package](../planning/README.md) was closed. One short file
per decision, numbered in the order they were taken.

A record is never edited to say something different. When a decision changes, a new record is
added and the old one gets a line pointing to it.

| # | Decision | Status |
| --- | --- | --- |
| [0001](0001-runtime-and-toolchain-versions.md) | Runtime and toolchain versions | Accepted |
| [0002](0002-database-bootstrap-outside-migrations.md) | Roles and extensions are created by a bootstrap script, not by migrations | Accepted |
| [0003](0003-first-tenant-table-in-phase-0.md) | The first per-user table ships in Phase 0 | Accepted |
| [0004](0004-deployment-topology-on-coolify.md) | Deployment topology on Coolify | Proposed |
| [0005](0005-web-scaffold-scope.md) | The web scaffold has no router and no service worker yet | Accepted |
| [0006](0006-references-between-tenant-tables-match-the-owner.md) | References between tenant tables also match the owner | Accepted |
| [0007](0007-background-work-and-dependency-versions.md) | Background work on Celery and Redis, and how new dependencies are versioned | Accepted |
| [0008](0008-model-gateway-calls-and-keys.md) | How the worker calls the model gateway, and where its keys live | Accepted; deployment settled by 0014; worker's key superseded by 0013 |
| [0009](0009-first-run-wizard-scope.md) | What the first-run wizard collects in Phase 1 | Accepted |
| [0010](0010-telegram-linking-and-delivery.md) | Telegram: linked by polling from the worker, delivered once, quiet hours per user | Accepted; token location superseded by 0013 |
| [0011](0011-url-capture-and-admin-move-to-phase-2.md) | Capture from a URL and the Django admin move to Phase 2 | Accepted |
| [0012](0012-off-host-backups-on-oci-object-storage.md) | Off-host backups go to an OCI Object Storage bucket that only one key can reach | Accepted |
| [0013](0013-worker-secrets-are-coolify-variables.md) | The worker's secrets are Coolify variables, shared with the api | Accepted |
| [0014](0014-gateway-spike-passed.md) | The gateway spike passed: the worker stays on LiteLLM's Anthropic endpoint | Accepted |
| [0015](0015-experience-bank-and-document-import.md) | The experience bank's shape, and how a document becomes a proposal for it | Accepted |
| [0016](0016-sources-pacing-and-polling-in-the-database.md) | A source's pacing, its breaker and a board's schedule live in the database | Accepted |
| [0017](0017-adzuna-is-discovery-only.md) | Adzuna finds postings and does not get them judged; what it estimates is not a fact | Accepted |
| [0018](0018-admin-on-an-internal-host-and-a-shared-catalog-of-companies.md) | The admin is served on an internal host only, and the catalog of companies is shared | Accepted |
| [0019](0019-capture-from-an-address.md) | Capture from an address: three kinds of address, and a fetch that cannot be turned inward | Accepted |
| [0020](0020-geocoding-offices-only-and-the-transit-ladder.md) | Only offices are geocoded, and an office's transit is the best rung of the ladder | Accepted |
| [0021](0021-ranking-stages-one-and-two.md) | Ranking's first two stages: reasons on record, and embeddings that only order a queue | Accepted |
| [0022](0022-judging-and-the-score.md) | Judging and the score: what the model is asked, what code checks, and how the number is made | Accepted; kind of work and standing versions added by 0067 |
| [0023](0023-the-feed-and-what-a-person-can-do-with-a-posting.md) | The feed: reached through a person's own rows, and shared rows are never deleted | Accepted; thumbs replaced by 0066 |
| [0024](0024-calibration-labels-frozen-sets-and-the-evaluation.md) | Calibration: blind labels, frozen sets, and an evaluation that sends nothing unasked | Accepted; sample order refined by 0066 |
| [0025](0025-email-and-browser-notifications.md) | Email and browser notifications: two more channels, and web push without a library | Accepted |
| [0026](0026-the-daily-digest-and-the-instant-alert.md) | The daily digest and the instant alert: once a day by a row, at once by a threshold | Accepted |
| [0027](0027-a-daily-task-runs-at-a-time-of-day.md) | A task that runs once a day runs at a time of day | Accepted; refined by 0064 |
| [0028](0028-a-persons-lists-and-judging-hold-what-they-can-see-today.md) | A person's lists and the judging hold only what they can see today | Accepted |
| [0029](0029-cv-pdf-rendering-and-its-checks.md) | How a CV becomes a PDF, and what every PDF is checked for | Accepted |
| [0030](0030-consistency-audit-between-a-persons-sources.md) | The consistency audit compares the bank with every document read into it | Accepted |
| [0031](0031-posting-analysis-belongs-to-the-application.md) | A posting analysis belongs to the application and reuses the feed's readings | Accepted |
| [0032](0032-a-tailored-cv-is-held-to-its-sources-in-code.md) | A tailored CV is chosen in code, rewritten by the model and held to its sources in code | Accepted; verb rule refined by 0034; words a slash joins read by 0065 |
| [0033](0033-cover-letters-are-flagged-not-refused.md) | Screening answers are the person's own; a cover letter is flagged, not refused | Accepted; answers drafted since 0063 |
| [0034](0034-the-cv-writer-is-measured-with-the-apps-own-checks.md) | The CV writer is measured with the app's own checks, and a verb the sources use may stay | Accepted; refines 0032 |
| [0035](0035-the-first-pass-filters-on-a-postings-reading-once-there-is-one.md) | The first pass filters on a posting's reading once there is one | Accepted; changes stage 1 of 0021 |
| [0036](0036-an-office-is-asked-about-once-per-company-and-city.md) | An office is asked about once per company and city, after what is known is used | Accepted; adds to 0020 |
| [0037](0037-a-company-shown-again-has-its-postings-back-at-once.md) | A company shown again has its postings back at once, with the scores they had | Accepted; changes part of 0023 |
| [0038](0038-mailbox-passwords-are-sealed-for-the-mail-reader-alone.md) | Mailbox passwords are sealed for the mail reader alone | Accepted; adds to 0013 |
| [0039](0039-what-mail-is-read.md) | What mail is read: the sender list and the fetch | Accepted |
| [0040](0040-a-message-is-read-into-one-kind-with-its-own-words.md) | A message is read into one kind, with its own words | Accepted; email allowance replaced by 0058 |
| [0041](0041-a-message-is-linked-and-proposed-never-applied.md) | A message is linked and proposed, never applied | Accepted |
| [0042](0042-other-senders-are-suggested-by-rules-and-read-once-approved.md) | Other senders are suggested by rules, and read once approved | Accepted |
| [0043](0043-the-acceptance-replays-a-set-in-a-clean-account.md) | The acceptance replays a set in a clean account | Accepted |
| [0044](0044-candidate-models-for-judging.md) | Candidate models for judging, a daily call limit the operator can set, and the line in view | Accepted |
| [0045](0045-a-persons-own-focus-and-tags-on-a-company.md) | A person's own focus and tags on a company they follow | Accepted |
| [0046](0046-sector-tags-are-suggested-twenty-companies-to-a-call.md) | Sector tags are suggested twenty companies to a call, and kept only on a quote | Accepted |
| [0047](0047-the-companies-a-search-names-are-followed-once-their-board-is-found.md) | The companies a saved search names are followed once their own board is found | Accepted |
| [0048](0048-a-persons-model-calls-are-theirs-to-see-task-by-task.md) | A person's model calls are theirs to see, task by task | Accepted; dashboard added by 0059 |
| [0049](0049-what-a-call-sent-is-rebuilt-and-proven-by-its-hash.md) | What a call sent is built again from its source and proven by its hash, never stored | Accepted |
| [0050](0050-the-owner-sets-the-models-in-the-app-and-every-change-is-recorded.md) | The owner sets the models in the app, every change is recorded, and a new model is not held back by the evaluation | Accepted; judging again widened by 0067 |
| [0051](0051-a-remote-job-has-no-commute-to-score.md) | A remote job has no commute to score | Accepted |
| [0052](0052-the-web-client-has-a-design-system-and-a-sidebar-shell.md) | The web client has a design system and a sidebar shell | Accepted |
| [0053](0053-a-trial-names-its-effort-and-a-call-records-the-effort-it-asked-for.md) | A trial names its effort, and a call records the effort it asked for | Accepted |
| [0054](0054-an-acknowledged-application-has-a-stage-of-its-own.md) | An acknowledged application has a stage of its own | Accepted |
| [0055](0055-an-office-is-searched-for-by-name-and-offered-not-placed.md) | An office is searched for on the map by the company's name, and what is found is offered, not placed | Accepted; adds to 0020 and 0036 |
| [0056](0056-an-office-looked-up-on-the-web-is-offered-like-one-found-on-the-map.md) | An office looked up on the web is offered like one found on the map | Proposed; taken up with changes by 0057 |
| [0057](0057-an-office-is-looked-up-on-the-companys-site-in-one-call-checked-against-what-it-cites.md) | An office is looked up on the company's site in one call, checked against what it cites | Accepted; adds to 0008 |
| [0058](0058-each-model-task-has-daily-limits-of-its-own-for-the-schedule-and-for-what-a-person-asks.md) | Each model task has daily limits of its own, apart for the schedule and for what a person asks | Accepted; adds to 0008 and 0050; replaces 0040's email allowance |
| [0059](0059-the-ai-usage-page-has-a-dashboard-over-a-period.md) | The AI usage page has a dashboard over a period, grouped four ways | Accepted; adds to 0048 |
| [0060](0060-a-tailored-cvs-summary-and-skills-line-are-proposed-with-its-lines.md) | A tailored CV's summary and skills line are proposed with its lines, checked in code and chosen by the person | Accepted; adds to 0032 |
| [0061](0061-a-forms-questions-come-from-a-paste-or-from-the-person.md) | A form's questions come from a paste or from the person, and code sorts them | Accepted; adds to 0033 |
| [0062](0062-facts-about-a-persons-circumstances-are-answered-in-code.md) | Facts about a person's circumstances are answered in code; self-identification never | Accepted |
| [0063](0063-a-forms-other-answers-are-drafted-flagged-and-kept-only-when-saved.md) | A form's other answers are drafted in one call, flagged like a letter, and kept only when the person saves them | Accepted; changes 0033's first point |
| [0064](0064-the-scheduler-keeps-when-each-task-last-ran-on-the-server.md) | The scheduler keeps when each task last ran on the server, so a deploy does not start every interval again | Accepted; refines 0027 |
| [0065](0065-words-a-slash-joins-are-read-as-if-written-apart.md) | Words a slash joins are read as if written apart by the checks of CV lines, letters and answers | Accepted; adds to 0032 |
| [0066](0066-a-posting-is-set-aside-with-a-reason-and-what-a-person-answered-is-labelled-first.md) | A posting is set aside with a reason, and what a person answered is labelled first | Accepted; changes part of 0023, adds to 0024 |
| [0067](0067-the-judge-says-whether-a-job-is-the-tracks-kind-of-work.md) | The judge says whether a job is the track's kind of work, and verdicts from earlier instructions stand | Accepted; adds to 0022 and 0050 |
| [0068](0068-a-stated-limit-on-experience-rules-a-posting-out.md) | A stated limit on experience rules a posting out, and readings from the earlier prompt stand | Accepted; adds to 0022 |

## Format

```
# NNNN. Title

Date, status, and what it supersedes or refines (a decision-log number or another record).

## Context     what forced a decision
## Decision    what was decided
## Consequences what follows, including the costs
```
