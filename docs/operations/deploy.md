# Deploy runbook

How the app is deployed on a single server managed by Coolify, and how to check that a deploy is
sound. The reasoning behind the layout is in
[ADR 0004](../adr/0004-deployment-topology-on-coolify.md).

**Status on 2026-11-29: Phase 0 deployed, sections 5 and 6 passed; Phase 1 (section 7) deployed
and its steps run, see its own status.** Section 5 passed on 2026-11-24: `verify`, the smoke test with two users and HSTS on,
`make hygiene`, and a browser sign-in. Section 6 passed on 2026-11-27: backups go to an off-host
bucket ([ADR 0012](../adr/0012-off-host-backups-on-oci-object-storage.md)), and a restore drill
of a backup run by hand is recorded; a scheduled run was seen in the bucket on 2026-11-29.
Before the server existed, the image, `migrate` followed by `api`, the mounted credential, `api`
refusing that credential and bootstrap-then-restore were rehearsed locally with Docker. The
Coolify-specific steps were written from Coolify's documentation (version 4.7); the server runs
4.3.23, and the steps below are corrected where the first deploy found them wrong. Rows still
marked **verify** were not checked on that deploy.

## 0. Server facts: go or no-go

Run these on the server before anything else. Everything below assumes the answers.

```sh
uname -m                                   # architecture
nproc                                      # CPU cores
free -h                                    # memory, total and available
df -h / /var/lib/docker                    # disk
docker version --format '{{.Server.Version}}'
```

The Coolify version is shown at the top of its sidebar, and on every container it deploys:
`docker inspect <container> --format '{{index .Config.Labels "coolify.version"}}'`.

| Fact | Needed | Found on 2026-11-22 |
| --- | --- | --- |
| Architecture | `x86_64` or `aarch64`; the image builds on either | `aarch64`, the architecture the local rehearsal built and ran on |
| CPU cores | 2 or more (Coolify's own minimum) | 2 |
| Memory available with Coolify running | About 1 GB for Phase 0 (Postgres and two web workers). The full service list in the plan (Redis, two workers, the scheduler, the model gateway) needs roughly 3 GB more. Both figures are estimates: measure with `docker stats` after the first deploy | 9.0 GiB available of 11 GiB, and 4 GiB of swap unused |
| Free disk | 10 GB or more; each build keeps a Node layer and a Python layer | 23 GB free of 49 GB. Docker's data directory is on the root filesystem, so images, the build cache, the database volume and local backup copies all draw on it |
| Coolify | 4.x | 4.3.23, with Traefik 3.6 as its proxy |

**Go** on every row.

**No-go** if memory or disk is short: fix that first, because a build that runs the server out
of memory takes Coolify down with it.

## 1. Database

1. In Coolify, create a **PostgreSQL** database resource and choose the **PGVector 18** image
   (`pgvector/pgvector:pg18`). Keep the generated superuser password in Coolify. Do not give the
   database a public port.
2. Start it, then create the roles, the `jobseeker` database and the extensions. From a checkout
   of this repository on the server, with two new passwords of your choosing:

   ```sh
   read -rs MIGRATOR_DB_PASSWORD && read -rs APP_DB_PASSWORD
   docker exec -i \
     -e MIGRATOR_DB_PASSWORD="$MIGRATOR_DB_PASSWORD" -e APP_DB_PASSWORD="$APP_DB_PASSWORD" \
     <database-container> bash -s < infra/postgres/bootstrap.sh
   ```

   The script is idempotent. Run it again later with `LITELLM_DB_PASSWORD` set to add the model
   gateway's database (Phase 1), or with new values to rotate a password.
3. Note the database's internal hostname from Coolify's **internal URL** for the resource. The
   two DSNs used below are:

   ```
   postgres://migrator:<password>@<internal-host>:5432/jobseeker
   postgres://app:<password>@<internal-host>:5432/jobseeker
   ```

## 2. The schema owner's credential

Coolify gives every variable set in its UI to every service of a compose application, so the
`migrator` DSN must not be one. It is a file on the server, mounted into the `migrate` service
only. The container runs as uid 999.

```sh
sudo install -d -m 700 -o 999 -g 999 /data/job-seeker/secrets
sudo sh -c 'umask 077; cat > /data/job-seeker/secrets/migrator_database_url'   # paste the DSN, Ctrl-D
sudo chown 999:999 /data/job-seeker/secrets/migrator_database_url
sudo chmod 400 /data/job-seeker/secrets/migrator_database_url
```

## 3. Application

1. Create an **Application** from the Git repository with the **Docker Compose** build pack.
   - Base Directory: `/`
   - Docker Compose Location: `/infra/docker-compose.coolify.yml`
2. Under **Advanced**, enable **Connect to Predefined Network**, so the services can reach the
   database resource.
3. Add the domain to the `api` service with the container port as a suffix, for example
   `https://jobs.example.org:8000`. Coolify's proxy issues the certificate. A compose
   application has one domain field per service; if the services are not listed, press
   **Reload Compose File**. Leave `migrate` without a domain. The domain reaches the proxy only
   through labels written at deploy time, so saving the field is not enough: **Redeploy**.
4. Set the variables:

   | Variable | Value |
   | --- | --- |
   | `DJANGO_SECRET_KEY` | 50 or more random characters: `python3 -c "import secrets; print(secrets.token_urlsafe(64))"` |
   | `DJANGO_ALLOWED_HOSTS` | The public hostname only: `jobs.example.org`, with no scheme, port or trailing slash |
   | `APP_DATABASE_URL` | The `app` DSN from step 1 |
   | `TRUSTED_PROXY_COUNT` | `1`; `2` if a CDN sits in front of Coolify's proxy |
   | `DJANGO_HSTS_SECONDS` | `0` for the first deploy; `31536000` once HTTPS is confirmed |

   Mark every variable as not available at build time; the label of that option depends on the
   Coolify version. Left as it is, Coolify adds each variable to the Dockerfile as a build
   argument (a deployment log of 2026-11-29 shows `Added 3 ARG declarations` and one
   `--build-arg` per variable), and nothing in either image needs one while building.
5. Deploy. `migrate` runs and exits; `api` starts after it and becomes healthy when `/health`
   answers.

**Seen on the server on 2026-12-02** (ADR 0004): every assumption below held and no fallback
was needed. On a new server, check them again, and use the fallback if one does not hold:

| Assumption | How to check | Fallback |
| --- | --- | --- |
| `api` waits for `migrate` (`depends_on` with `service_completed_successfully`) | The `migrate` container's log shows the migrations before `api`'s first log line | Run migrations by hand before each deploy that has them: `docker run --rm --network coolify -e DJANGO_SECRET_KEY=unused -e DATABASE_URL_FILE=/run/secrets/migrator_database_url -v /data/job-seeker/secrets/migrator_database_url:/run/secrets/migrator_database_url:ro <image> migrate` |
| The absolute bind mount reaches `migrate` unchanged | `migrate` connects; a missing file fails with "No such file" | Same command as above, and remove the `migrate` service from the compose file |
| The schema owner's DSN is absent from `api` | `docker exec <api-container> env \| grep -c migrator` prints `0` | Do not proceed until it does |
| The finished `migrate` container does not mark the deployment unhealthy (`exclude_from_hc`) | The deployment shows as healthy | Same as the first row |

**When the site does not answer**, while `api` shows as healthy. Its health check calls
`localhost` from inside the container, so it passes even when no outside request can reach the
app.

| Symptom from outside | Cause | Fix |
| --- | --- | --- |
| The certificate is `CN=TRAEFIK DEFAULT CERT`; HTTP gives 404 | The proxy has no route for the host: `docker inspect <api-container>` shows no `traefik.*` label | Set the domain on the `api` service and redeploy (step 3). A container created before the change still lacks the labels |
| Every path, `/health` included, gives an empty `Bad Request (400)` from gunicorn | Django rejects the `Host` header: `DJANGO_ALLOWED_HOSTS` is missing the hostname or carries a scheme or port | Correct the variable and redeploy |

## 4. Users

There is no sign-up. Create each account from the `api` container; the password is prompted for
and never passed as an argument:

```sh
docker exec -it <api-container> entrypoint manage create_user someone@example.org --role owner
docker exec -it <api-container> entrypoint manage create_user other@example.org --role member
```

## 5. Acceptance

Run after the first deploy and after any change to tenancy, authentication or the deployment.

```sh
# On the server: the role, the classification of every table, and the policy on every tenant
# table, as the database really enforces them. Read-only.
docker exec <api-container> entrypoint manage verify

# From your own machine: the public surface and a real sign-in for each user.
scripts/smoke.py https://jobs.example.org --user someone@example.org --user other@example.org

# From your own machine: nothing personal, no stray document and no personal email anywhere in
# the git history.
make hygiene
```

Run `verify` after creating the users. Its last check counts the tenant rows readable with no
user set, and it only tests something once tenant rows exist: in Phase 0 nothing writes a
profile, so it reports 0 on an empty table. The role and policy checks are what it proves until
then.

`smoke.py` requires the HSTS header on an `https://` URL, so it reports one failure while
`DJANGO_HSTS_SECONDS` is `0`. That is the signal to raise it: every other check passing means
HTTPS works. If it fails at once with `CERTIFICATE_VERIFY_FAILED: unable to get local issuer
certificate`, the local Python has no CA certificates (the python.org installer on macOS ships
without them): run `Install Certificates.command` from its folder in `/Applications`. A
`self signed certificate` error instead is the server's: see the table in section 3.

The catalog meta-test and the canary isolation suite run on every commit in CI against a real
Postgres, as the `app` role. `verify` applies the same catalog rules to the deployed database.

Then open the site in a browser, sign in as each user, and confirm each sees the empty app.

## 6. Backups

Coolify's scheduled backup goes to a bucket on OCI Object Storage that only one key can reach
([ADR 0012](../adr/0012-off-host-backups-on-oci-object-storage.md)). Coolify does not encrypt the
archive, so encryption is a property of the bucket.

### 6.1 The bucket and its key

OCI's S3 credentials, Customer Secret Keys, act with every permission of the user that owns
them, so the key Coolify holds belongs to a user that can do nothing else. Menus are those of
the OCI console in English.

1. **Read the root's policies first** (Identity & Security → Policies). A compartment inherits
   every policy above it: a statement `in tenancy` that grants `objects`, `object-family`,
   `buckets` or `all-resources` to anyone other than the administrators, with no condition on a
   bucket's name, would reach the backups.
2. **Compartment**: Identity & Security → Compartments → Create Compartment, `jobseeker`, under
   the root.
3. **Bucket**: Storage → Buckets, in that compartment and in the region the endpoint will name.
   `jobseeker-backups`, Standard tier, auto-tiering, versioning and object events off,
   Oracle-managed encryption. It stays private; never create a pre-authenticated request for it.
4. **Retention rule** on the bucket: time-bound, 7 days, not locked. Nothing younger can be
   deleted or overwritten, even with Coolify's key.
5. **Group and user**, in the Default identity domain: a group `jobseeker-backup`, and a user in
   it whose only capability (**Edit user capabilities**) is **Customer secret keys**. It needs
   no password.
6. **Policy**, attached to the root:

   ```
   Allow group jobseeker-backup to read buckets in compartment jobseeker where target.bucket.name = 'jobseeker-backups'
   Allow group jobseeker-backup to manage objects in compartment jobseeker where target.bucket.name = 'jobseeker-backups'
   ```

   A compartment path is relative to where the policy is attached: from the root it is
   `jobseeker`, never `<root name>:jobseeker`, which fails with "does not exist or is not part
   of the policy compartment subtree".
7. **Key**: on the user, **Customer secret keys → Generate secret key**. The secret is shown
   once: paste it straight into Coolify.
8. **Coolify → S3 Storages → Add**: the endpoint
   `https://<namespace>.compat.objectstorage.<region>.oci.customer-oci.com` (the namespace from
   `oci os ns get` in Cloud Shell, the region identifier from **Manage regions**), the bucket,
   the same region identifier, and the key. Validate.

| Validation fails with | Look at |
| --- | --- |
| `SignatureDoesNotMatch` | The region field against the endpoint's region, or the secret |
| 404 or `NoSuchBucket` | The namespace or the bucket name; or the policy, because OCI often answers 404 where it does not authorize |
| 403 | The group, compartment or condition in the policy, and whether the user is in the group |

### 6.2 The scheduled backup

1. On the database resource, add a **scheduled backup**, daily, with S3 on and the storage from
   6.1:
   - **Databases to back up: `jobseeker`.** The default is the resource's default database,
     which holds nothing of the app.
   - **Backup all databases: off.** It runs `pg_dumpall` into a compressed plain file that the
     drill cannot read, and that carries the roles' password hashes.
   - **Retention**: a few local copies, because the disk is shared with the images and the
     database volume; more S3 copies than the retention rule covers, or Coolify's pruning fails
     on protected objects.
2. Run one backup by hand and confirm `pg-dump-jobseeker-<timestamp>-<id>.dmp` appears in the
   bucket. Try to delete it from the console: the retention rule must refuse.
3. Do a restore drill and record it: see [restore-drills.md](restore-drills.md). Download the
   archive from the console, signed in as yourself.

What Coolify produces, per its source and confirmed on 4.3.23 by the drill of 2026-11-27: a
`pg_dump --format=custom` archive of the one database, owners and privileges kept, uploaded with
the MinIO client. It contains no roles, so recovery is always: create a database resource, run
`bootstrap.sh`, restore
(`docker exec -i <database-container> pg_restore -U postgres -d jobseeker --exit-on-error < archive.dmp`),
then point both DSNs (`APP_DATABASE_URL` and the file from section 2) at the new resource's
internal host and redeploy. The archive is taken by the database's superuser, which row-level
security does not filter, so it holds every user's rows.

## 7. Phase 1: background work, the model gateway, Telegram and the demo

**Status on 2026-11-29: every step from 7.1 to 7.6 run on the server.** The worker, the
scheduler and the broker run, and scheduled tasks are recorded in `/api/operations`. The gateway
is deployed, the worker's key created, and the spike passed
([ADR 0014](../adr/0014-gateway-spike-passed.md)). The api holds no Anthropic or LiteLLM key, and
`verify` passed on the deployed database. Refusal fallbacks were turned on after the spike. That deploy found three faults, fixed since:
tasks were sent to a queue the worker did not read, the broker shared its name with Coolify's
own Redis, and the gateway's address was not the documented one. Do the steps in this order
before deploying a Phase 1 commit, because the compose file refuses to start without
`REDIS_PASSWORD`.

### 7.1 Variables for the app

| Variable | Value |
| --- | --- |
| `REDIS_PASSWORD` | Required. 32 or more random characters. Redis is on the shared predefined network |
| `APP_BASE_URL` | `https://jobs.example.org`, for links in pushed messages |
| `TELEGRAM_BOT_USERNAME` | The bot's username without `@`, once the bot exists (7.4). Empty hides the option |
| `LLM_GATEWAY_URL` | `http://litellm:4000` once the gateway runs (7.3). Empty: captures are filled in by hand |
| `LLM_GATEWAY_KEY` | The worker's budget-capped key, once the gateway runs (7.3). Empty: no gateway |
| `LLM_REFUSAL_FALLBACKS` | `1` once the spike's fallback check has passed (7.3). Off: a refusal is recorded as a failure |
| `TELEGRAM_BOT_TOKEN` | The bot's token, once the bot exists (7.4). Empty: nothing is pushed to Telegram |
| `DEMO_SEED` | `1` to rebuild the guest's synthetic tenant on every deploy |
| `DEMO_LOGIN_ENABLED` | `0` until 7.6 has passed on this instance, then `1` |
| `HTTP_USER_AGENT` | Optional: add a contact address to the default `job-seeker/0.1 (...)` |

### 7.2 The worker's secrets

`LLM_GATEWAY_KEY` and `TELEGRAM_BOT_TOKEN` are ordinary variables of the app (7.1). Only the
worker uses them, but Coolify gives every variable to every service, so the api holds them too
(ADR 0013). What keeps that tolerable: the gateway key has a hard budget (7.3), and the
Anthropic key never enters this app, only the gateway's.

**Verify** after the deploy: `docker exec <api-container> env | grep -c -E 'ANTHROPIC|LITELLM'`
prints `0`.

### 7.3 The model gateway (needs the Anthropic key)

1. Re-run the bootstrap with `LITELLM_DB_PASSWORD` set, which adds the `litellm` role and
   database (section 1).
2. Create a second Coolify application from this repository with the Docker Compose build pack:
   Base Directory `/infra/litellm`, Docker Compose Location `/docker-compose.coolify.yml`.
   Enable **Connect to Predefined Network**. Give it **no domain**.
3. Its variables: `ANTHROPIC_API_KEY`, `LITELLM_MASTER_KEY` (a long random string; LiteLLM's
   documentation asks that it start with `sk-`, **verify**) and `LITELLM_DATABASE_URL`
   (`postgres://litellm:<password>@<db-host>:5432/litellm`). Deploy.
4. The gateway's name on the predefined network is its compose service name, `litellm`, so
   its address is `http://litellm:4000`. Found on 2026-11-29: on the `coolify` network the container answers to that name
   and to its container name, which changes with every deploy; `litellm-<application uuid>`,
   the form Coolify's documentation gives, does not resolve. The server itself resolves neither,
   so calls go through a throwaway container on that network:

   ```sh
   docker inspect $(docker ps -qf name=litellm-) \
     --format '{{range $n, $c := .NetworkSettings.Networks}}{{$n}}: {{$c.Aliases}}{{"\n"}}{{end}}'
   docker run --rm --network coolify curlimages/curl -sS http://litellm:4000/health/liveliness
   ```

   The second answers `"I'm alive!"` once the gateway has applied its migrations, about a minute
   after its first start. `-sS` matters: `-s` alone hides a name that does not resolve.
5. Create the worker's key with a hard budget; adjust the budget to taste:

   ```sh
   read -rs LITELLM_MASTER_KEY
   docker run --rm --network coolify curlimages/curl -sS http://litellm:4000/key/generate \
     -H "Authorization: Bearer $LITELLM_MASTER_KEY" -H 'Content-Type: application/json' \
     -d '{"key_alias": "worker", "models": ["extractor", "fit-judge", "email-classifier", "writer"],
          "max_budget": 20, "budget_duration": "30d"}'
   ```

   The answer is JSON; its `key` field is the worker's key. Set it as `LLM_GATEWAY_KEY` and the
   address as `LLM_GATEWAY_URL` in the app, and redeploy it.
6. **Run the spike** (implementation plan, section 3.4), on the worker:
   `docker exec <worker-container> entrypoint manage llm_spike`. It makes six small calls and
   prints PASS or FAIL for structured output, caching, adaptive thinking with effort, refusal
   fallbacks, and web search with citations (the last two are informational; the web search
   line is what the office lookup of [ADR 0057](../adr/0057-an-office-is-looked-up-on-the-companys-site-in-one-call-checked-against-what-it-cites.md)
   needs, and its detail says how many results and citations came back; an HTTP 400 there can
   mean that the gateway refused the tool or that web search is off for the organisation in the
   Claude Console). If any of the first three fails, set
   `LLM_GATEWAY_URL` to `http://litellm:4000/anthropic` and `LLM_MODEL_EXTRACTOR` (and
   the other `LLM_MODEL_*`) to `claude-opus-5-5`, redeploy and run it again. If fallbacks pass,
   `LLM_REFUSAL_FALLBACKS=1` turns them on. The run of 2026-11-29 passed all four
   ([ADR 0014](../adr/0014-gateway-spike-passed.md)). Run it again after changing the gateway's
   image or the model behind an alias, and record a different result in a new ADR.

### 7.4 Telegram (needs a bot)

Create a bot with Telegram's BotFather. Its token goes to `TELEGRAM_BOT_TOKEN`, its username
to `TELEGRAM_BOT_USERNAME`, both in the app (7.1). No webhook is registered: the worker polls.
Then link a chat from the app's settings and press **Send a test**.

**Check that the worker has the token, not only the app the username.** With the username set
and no token, Settings offers a link that nobody reads (seen on 2026-12-02, ADR 0010). Every
`notifications.poll_telegram` run then fails in **Operations** with `TelegramHalfConfigured` and
`token_missing`; a token Telegram refuses, or a webhook set on the bot, fails it with
`TelegramUnavailable` and the status (`http_401`, `http_409`). Before that change both were
recorded as `ok`. A `/start` sent to the bot by hand, with no code, must be answered within a
minute with "That link has expired or is not valid".

**Found on 2026-11-29 by reading the code, fixed since (`ee4f69a`):** the HTTP library logged
every request's full address, and the bot's token is part of its address, so a worker that had
the token wrote it to its log once a minute. Every commit after that fix silences the library by
name. On an instance that ran an older commit with the token set, replace the token, because the
old one is in whatever kept the worker's log. (On the first instance the worker had no token
until after the fix, so nothing was logged.) Check, after deploying:

```sh
# 0 once the fix is deployed (count again after a few minutes of the new container running)
docker logs --since 10m $(docker ps -qf name=worker-) 2>&1 | grep -c 'api.telegram.org'
```

In Telegram, send `/revoke` to BotFather for the bot, set the new token as `TELEGRAM_BOT_TOKEN`
and redeploy. Linked chats stay linked: the link is to the bot, not to its token.

### 7.5 The worker and the scheduler

`worker`, `beat` and `jobseeker-redis` start with the app. **Verify**: as the owner, `GET /api/operations`
lists every scheduled task, and none is `overdue` once a few minutes have passed (the daily
housekeeping is overdue until its first run, a day after the first deploy at most).

A service that others reach by name needs a name no other resource on the server uses. Coolify
makes each compose service name an alias on the predefined network, and a name that two
containers share resolves to both. Found on 2026-11-29: a service called `redis` shared the name
with Coolify's own Redis, and the worker was given both addresses. To see what a name resolves
to from inside a service:

```sh
docker exec $(docker ps -qf name=worker-) \
  python -c "import socket; print(socket.gethostbyname_ex('jobseeker-redis')[2])"
```

It prints one address.

`beat` keeps when each task last ran in `/data/job-seeker/beat` on the server, mounted at
`/var/lib/beat` ([ADR 0064](../adr/0064-the-scheduler-keeps-when-each-task-last-ran-on-the-server.md)).
Kept inside the container, as it was until 2026-12-08, the schedule was forgotten at every
deploy, and each task waited a whole interval from the deploy before running: after a few
deploys less than 30 minutes apart, the tasks that run every 30 minutes were `overdue`. The
container runs as uid 999. Make the directory before the first deploy on a new server, and on
an instance deployed before this was added, before the deploy that brings it:

```sh
sudo install -d -m 700 -o 999 -g 999 /data/job-seeker/beat
```

A deploy without it still schedules everything. Docker makes the directory, owned by root, and
`beat`, which cannot write there, keeps its schedule in `/tmp` as before and says so each time
it starts. The same command then gives that directory to uid 999; restart `beat` after it:
`docker restart $(docker ps -qf name=beat-)`.

**Verify** after the deploy:

```sh
# ". db -> /var/lib/beat/celerybeat-schedule", and no "cannot write"
docker logs $(docker ps -qf name=beat-) 2>&1 | grep -E 'db -> |cannot write'
# celerybeat-schedule (and its -shm and -wal files while beat runs), owned by 999
sudo ls -ln /data/job-seeker/beat
```

**Verify** after the next deploy that each task kept its times across it: one that came due
while `beat` was down ran once as soon as it was back, and the others ran when their interval
came, counted from their last run and not from the deploy. **Operations** shows no task
`overdue` because of deploys, even two less than 30 minutes apart.

### 7.6 Phase 1 acceptance

1. Section 5 again: `verify`, the smoke test, `make hygiene`.
2. A pasted posting becomes an application in under a minute, from **Add posting**: with the
   gateway, the fields arrive filled in; without it, they are typed in.
3. A next action due today produces one notification, in the app and in Telegram outside quiet
   hours, and no second one on later scans.
4. Only then set `DEMO_LOGIN_ENABLED=1`. As the guest: every page opens, and any change answers
   403 without signing the guest out.

## 8. Routine operations

- **Deploy**: push to `main` and deploy from Coolify. Migrations run first, as above. Once the
  instance holds real data, run a backup by hand before deploying a commit that has migrations.
- **Roll back**: redeploy the previous commit from Coolify. Migrations are not reversed
  automatically; a release that needs a schema rollback says so in its commit message. Reverse
  it before redeploying, with the newer image, which has the migration files:
  `docker run --rm --network coolify -e SERVICE_NAME=migrate -e DJANGO_SECRET_KEY=unused -e DATABASE_URL_FILE=/run/secrets/migrator_database_url -v /data/job-seeker/secrets/migrator_database_url:/run/secrets/migrator_database_url:ro <image> manage migrate <app> <migration>`.
  `SERVICE_NAME=migrate` is required: without it, `tenancy.E003` refuses the schema owner.
- **Rotate a database password**: run `bootstrap.sh` with the new value, then update
  `APP_DATABASE_URL` in Coolify or the file from section 2, and redeploy. The script sets both
  passwords on every run, so give the current one for the role that is not changing. Once the
  `app` password changes, new connections fail until the redeploy is done (a connection is
  reused for 60 s at most), so do the two back to back.
- **Rotate the backup key**: generate a second Customer Secret Key on the backup user (a user can
  hold two), put it in Coolify's S3 storage, validate, run a backup, then delete the old key.
- **Housekeeping**: expired sessions, finished sign-in throttle windows and old task records are
  cleared daily by the `operations.housekeeping` task; `entrypoint manage clear_expired` does the
  first two by hand.
- **What runs where**: `/health` says the process is up and touches no database. The `api`
  container refuses to start if its database role could bypass row-level security; if a deploy
  fails at start with an error mentioning `tenancy.E00x`, the DSN is wrong, not the code.

## 9. Phase 2: evidence, discovery and ranking

**Status on 2026-11-30: deployed. Seen on the server: the probes of 9.3, the tunnel and the
catalog of 9.5, the first readings of 9.4, `verify` with the commute ladders (9.1, 9.7), the
transit seed (9.7), embeddings (9.8), reproducible scores (9.9) and the first daily upkeep
(9.14).** Seen on 2026-12-04: the daily digest by Telegram and by email (9.12, 9.13). Browser
notifications are not set up, by the owner's choice for now, so the phase's acceptance has two
of its three channels. Every step below that has not been run there is marked **verify**.
Phase 2 adds no service to the compose file.

Nothing below has to be done at once. Every part is off until what it needs is there, and the
app runs as before without it:

| Section | What it turns on | What it needs from you |
| --- | --- | --- |
| 9.2 | The experience bank and the import of a CV | Nothing new |
| 9.3 | Reading the boards of followed companies | A contact address in `HTTP_USER_AGENT` |
| 9.4 | Saved searches | An Adzuna account |
| 9.5 | The admin, and companies to follow | An SSH tunnel; the list of companies |
| 9.6 | Capture from an address | Nothing new |
| 9.7 | The commute in the score | One run of `seed_transit`; optionally `GEOCODER` |
| 9.8 | Ordering postings by closeness to a track | An OpenAI key in the gateway's resource |
| 9.9, 9.10 | Judging, scores and the feed | Nothing new: the gateway of 7.3 |
| 9.11 | Measuring the ranking | Thirty to fifty labels, and paid model calls |
| 9.12 | Email and browser notifications | A mail account; a key pair made on the server |
| 9.13 | The daily digest and the instant alert | Nothing new |
| 9.14 | The daily upkeep at a fixed time | Nothing |

### 9.1 Before deploying a Phase 2 commit

The instance holds real data, and most Phase 2 commits carry a migration. Each one says so in its
commit message, and each only adds tables or columns: no existing row is rewritten.

1. Run a backup by hand from Coolify (section 6.2) and see it in the bucket.
2. Deploy. `migrate` runs first, as always.
3. `docker exec $(docker ps -qf name=api-) entrypoint manage verify` passes. It reads
   every table's class and policy from the database, so a new per-user table that lost its policy
   on the way would fail here. Seen on 2026-11-30 with every Phase 2 table in place:
   `verify: all checks passed`.

### 9.2 The experience bank

No server step. Roles and bullets are typed on the **Experience** page.

Reading a CV or a profile export into a proposal uses the gateway of 7.3 through the `extractor`
alias, which the worker's key already allows. The call is its own task, `bank-import`, with a
five-minute timeout, and the worker task that makes it runs under a seven-minute limit instead
of the usual five.

**Verify** on the server, as a member: **Experience → Read a document**, with a PDF that has a
text layer. Within a few minutes the page shows the proposed roles; nothing is in the bank until
**Save**. Without the gateway the page says so and shows the text it read. Seen on the server:
a CV read on 2026-11-29 is a source of the consistency audit (10.2) on 2026-12-04.

### 9.3 Sources

Nothing is asked of any source until a company with a board exists in the catalog (9.5). From then on `sources.poll_boards` runs every 15 minutes and reads the boards that
are due; a board is due every 6 hours, and when it is due is a column on its company, not a
timer in the scheduler, so a deploy does not reset it.

| Variable | Value |
| --- | --- |
| `HTTP_USER_AGENT` | The default names the app. Add a contact address, so a source that minds can say so: `job-seeker/0.1 (self-hosted job-search assistant; contact: you@example.org)` |

Probe a live board of each system. The probe makes one request to the source, in its turn, and
writes nothing to the catalog; each run is recorded in `source_runs`. Replace the board names
with companies' own (the last part of their board's address):

```sh
docker exec $(docker ps -qf name=worker-) entrypoint manage probe greenhouse <board>
docker exec $(docker ps -qf name=worker-) entrypoint manage probe ashby <board>
docker exec $(docker ps -qf name=worker-) entrypoint manage probe lever <board>
```

Each prints how many postings it read, how many entries it did not understand and why, and
ends with `OK`. `CHANGED` means the source answered in another shape than the one documented;
`PAUSED` means it answered 429 or 403 and will not be asked again for six hours.

Run on 2026-11-29 against one live board of each system: every entry was understood and each
probe ended `OK`. That was the first time Lever's format, written from its documentation, met a
live board, and it held. Run a system's probe again when its runs start ending `changed`.

A source that refuses (429 or 403) is paused at once for six hours, and one that fails three
times in a row for one hour. The owner gets one notification per pause. As the owner,
**Operations** in the app shows each source's state and every scheduled task.

### 9.4 Saved searches on Adzuna (needs an Adzuna account)

A person saves a search in **Settings → Saved searches**; `sources.run_saved_searches` runs
every 30 minutes and asks Adzuna for each search that is due, once a day per search. Without the
two variables below nothing is asked and the page says the server is not set up.

1. Register at developer.adzuna.com and create an application. Read the terms on that site
   before accepting them: they allow a personal job search, ask that every advert shown be
   labelled "Adzuna" with a link, and describe the free plan as being for evaluation.
2. Set the variables in the app and redeploy:

   | Variable | Value |
   | --- | --- |
   | `ADZUNA_APP_ID` | The application's id. Not a secret; it is also how the api knows searches can run |
   | `ADZUNA_APP_KEY` | The application's key. Only the worker uses it |

3. **Verify**: the account page on Adzuna's site shows the plan's limits. The app keeps its own
   ceiling of 60 requests a day (`ADZUNA_MAX_REQUESTS_PER_DAY`, read by the worker) and two
   pages per search; lower it if the plan allows less.
4. **Verify**: save a search, wait for the next run (up to 30 minutes), and see "N posting(s) so
   far" under it. As the owner, **Operations** lists Adzuna among the sources.
5. The key is in no log, though it travels in the address of every request:
   `docker logs --since 1h $(docker ps -qf name=worker-) 2>&1 | grep -c 'app_key'` prints `0`
   (seen on 2026-11-30, with ten searches being read).

Adzuna's format comes from its documentation. Seen on 2026-11-29: **Operations** listed Adzuna
with its first two readings and none failed, so the live answer has the documented outer shape;
how many postings they brought was not recorded. A reading that fails with "no results list"
had another shape: the run is in `source_runs` with the outcome `changed`.

Seen on 2026-12-04: 87 requests since the first, every one `ok`, about 17 a day for ten
searches, and 1,270 postings stored. Over the same thirty days Adzuna's own dashboard, for the
same application id, showed no hits at all: its **Stats** page lists only methods for the UK,
and the app asks about Canada. Measure the app's use by its own runs (**Operations**, or
`source_runs`), not by that page.

### 9.5 The admin, and filling the catalog of companies

The admin is the owner's tool for the shared catalog: companies and their offices, the collected
postings, each source's state and runs, and the scheduled tasks' records. It shows no per-user
table. It is not part of the public site: it is served only to requests addressed to a host
named in `DJANGO_ADMIN_HOSTS`, which the public proxy never forwards
([ADR 0018](../adr/0018-admin-on-an-internal-host-and-a-shared-catalog-of-companies.md)).

1. Set the variable in the app and redeploy:

   | Variable | Value |
   | --- | --- |
   | `DJANGO_ADMIN_HOSTS` | `localhost:8001`. Empty, the default, serves the admin nowhere |

2. From your own machine, open a tunnel to the api container. The container's address is found
   on the server by the second line; replace only the server's name:

   ```sh
   SERVER=<server>
   IP=$(ssh $SERVER 'D=docker; docker ps >/dev/null 2>&1 || D="sudo -n docker"; $D inspect -f "{{range .NetworkSettings.Networks}}{{.IPAddress}} {{end}}" $($D ps -qf name=api- | head -1) | cut -d" " -f1')
   if [ -n "$IP" ]; then ssh -N -L 8001:$IP:8000 $SERVER; else echo "no api container found: the line above says why"; fi
   ```

   The tunnel stays open, printing nothing, until Ctrl-C. The lookup uses `sudo` when the SSH
   user may not talk to Docker, and no tunnel is opened when it finds nothing. Found on
   2026-11-29: ssh accepts a forward to an empty address, and the browser then says only that
   the connection was reset. A container's address changes with every deploy, which looks the
   same: open the tunnel again after one.

3. **Verify**: open `http://localhost:8001/admin/` in Chrome or Firefox (Safari does not send a
   secure cookie to `http://localhost`) and sign in as the owner. The page is styled, which shows
   the image collected the admin's static files; a member's password is refused like a wrong one.
4. **Verify** that the public site has no admin: `https://jobs.example.org/admin/` shows the web
   app's own "Nothing here", never a sign-in form.

**Filling the catalog.** Three ways, none of which makes anybody follow anything. Give each
company its name as the company writes it: a saved search's result is attached to a company
by that name, compared exactly once case, punctuation and legal form are set aside, so
"Example Corp" does not match "ExampleCorp". A name is corrected in the admin.

- In the admin, **Companies → Add**, with the board's system and its name on that system (the
  last part of the board's address), and each office's street address and coordinates.
- In the app, any member: **Companies → Add a company**, from the address of the company's board
  or of one of its postings. The board is recognised from the address alone; whether it exists
  is found out by the next reading.
- From a file, for a researched list. The file stays out of the repository. Copy it to the
  server, then:

  ```sh
  docker cp companies.json $(docker ps -qf name=api-):/tmp/companies.json
  docker exec $(docker ps -qf name=api-) entrypoint manage import_companies /tmp/companies.json --dry-run
  docker exec $(docker ps -qf name=api-) entrypoint manage import_companies /tmp/companies.json
  ```

  The file is validated whole before anything is written, and loading it twice changes nothing.

After the first companies exist, within 15 minutes **Operations** shows the sources being read,
and each company on the **Companies** page says how many postings its board has. Seen on
2026-11-29 with one company on each system: every source "Being read", no reading failed.

The number beside a company counts its board's own postings. A search result with the same
employer's name is attached to the company as well, and is not counted there.

### 9.6 Capture from an address

No server step and no variable. **Add posting** now takes an address alone:

- On Greenhouse, Lever or Ashby the posting is asked for through that system's own API, in the
  source's turn like any other request to it.
- LinkedIn and Indeed are refused before any request, with the instruction to paste the text.
- Any other address is fetched once by the worker, and only if it is https, resolves to public
  addresses only, and stays so after every redirect. The connection goes to the address that
  was checked, not to the name again
  ([ADR 0019](../adr/0019-capture-from-an-address.md)).

**Verify** on the server, as a member:

1. The address of one posting on a board the app reads becomes a capture with its fields
   filled in, in under a minute.
2. A LinkedIn address is refused at once with the instruction to paste.
3. An address inside the server answers "that address is not on the public internet", and
   nothing was asked of it. `https://litellm/` is a safe one to try: the name resolves only on
   the server's own network.

### 9.7 Transit stops and office addresses

**The transit stops** are seeded once, by hand, from OpenStreetMap, and again whenever the
network changes (a new line opening). The command asks the public Overpass API four questions,
ten seconds apart, each of which may take a minute or two; the bus stops alone are a download
of several megabytes. Check first, then write:

```sh
docker exec $(docker ps -qf name=worker-) entrypoint manage seed_transit --dry-run
docker exec $(docker ps -qf name=worker-) entrypoint manage seed_transit
```

It prints a count per mode and per rapid-transit line and ends with "Wrote N stops". Seen on
2026-11-30, after the seed: 70 subway, 39 light-rail, 619 streetcar and 20,315 bus stops
stored, so the floors below let a real answer through. If an answer came back thinned out (a line missing, or far fewer stops of a mode than
exist), it refuses, says which, and keeps the stops already stored. The floors it checks
against were written from what Toronto's network should have, not from a real answer: if a
sound-looking seed is refused, the floor is what to look at
(`REQUIRED_LINE_STOPS` and `REQUIRED_MODE_STOPS` in `backend/apps/geo/transit.py`).

Until the stops are seeded, every office scores nothing on transit; nothing fails.

**Office addresses.** The commute is measured to an office's coordinates. They are typed in the
admin, come with an imported catalog file, or are found by a geocoder:

| Variable | Value |
| --- | --- |
| `GEOCODER` | `nominatim` to have OpenStreetMap's public geocoder place offices that have an address and no coordinates. Empty, the default, asks nobody |

With it set, `geo.locate_offices` asks about up to twenty offices every 30 minutes, one request
every two seconds or so, and stores each answer on the office: each address is asked about
once. The api reads it too, and stops asking a person for an office that is waiting to be
placed. Nominatim's usage policy asks for a User-Agent that names the app (`HTTP_USER_AGENT`, 9.3)
and at most one request a second. Only offices are ever sent to it. A person's home is typed,
or taken from the browser's own location, and goes nowhere
([ADR 0020](../adr/0020-geocoding-offices-only-and-the-transit-ladder.md)).

**Verify**: after a run, an office in the admin has coordinates and `nominatim` as its geocode
source, or `not_found` when the geocoder only knew the city. One marked `not_found` is placed by
hand; clearing the mark has it asked about again.

The same run then looks for companies by name, for the open office questions in "Waiting for
you" ([ADR 0055](../adr/0055-an-office-is-searched-for-by-name-and-offered-not-placed.md)): up
to ten a run, each company and city once ("Example Corp, Toronto"). A place found is not made
an office: the question shows it with a link to the map and fills the form, and it becomes the
office when a person presses "Add the office". Each answer, found or not, is listed on the
company's page in the admin under "searches on the map by name"; deleting one has it searched
for again at the next run.

**Verify**: the last runs' counts include `suggested` and `nothing_suggested`:

```sh
docker exec $(docker ps -qf name=api-) entrypoint manage shell -c "from apps.operations.models import TaskRun; [print(r.started_at.strftime('%m-%d %H:%M'), r.outcome, r.counts) for r in TaskRun.objects.filter(name='geo.locate_offices').order_by('-started_at')[:3]]"
```

A question whose company OpenStreetMap knows shows "OpenStreetMap has a place called ..." with
the form filled in, and its link opens that place on the map.

On the deployed database, `entrypoint manage verify` now also prints
`commute ladders: 0 problem(s)` (seen on 2026-11-30, with the stops seeded).

### 9.8 Ranking, and the `embedder` alias (needs an OpenAI key)

`ranking.rank` runs every 30 minutes for every member. It filters each posting a person can see
and stores why any was ruled out; with embeddings on, it then orders the rest by how close they
are to the person's tracks. Without embeddings that ordering is skipped and nothing fails: what
passed the filters is still judged (9.9), in the order it was found, newest first.

Each person sets their weights and preferences in **Settings → Ranking**. A profile from before
this deploy reads as the defaults; nothing about it has to be edited.

A new gateway alias needs three things, in this order. Until the third is done the worker gets
an answer of 401 or 403 for this alias, so `EMBEDDINGS_ENABLED` is set last.

1. **The alias**: `infra/litellm/config.yaml` now has `embedder`, pointing at OpenAI's
   `text-embedding-3-large`
   ([ADR 0021](../adr/0021-ranking-stages-one-and-two.md)). Redeploying the gateway picks it up.
2. **The provider key**, in the gateway's own Coolify resource, never in the app's:

   | Variable | Value |
   | --- | --- |
   | `OPENAI_API_KEY` | An OpenAI key. Used by the `embedder` alias only |

   Redeploy the gateway: a variable reaches a container only when it is deployed. Then see
   that the key arrived, by its length and never its value:

   ```sh
   docker exec $(docker ps -qf name=litellm-) printenv | awk -F= '/^(OPENAI|ANTHROPIC)_API_KEY=/ {print $1 ": " length($0)-length($1)-1 " characters"}'
   ```

   Zero characters, or no line for it, means the gateway has no such key.
3. **The worker's key must be allowed to call the alias.** The key from 7.3 lists the models it
   may call, and `embedder` is not among them. Update it with the master key:

   ```sh
   read -rs LITELLM_MASTER_KEY && read -rs WORKER_KEY
   docker run --rm --network coolify curlimages/curl -sS http://litellm:4000/key/update \
     -H "Authorization: Bearer $LITELLM_MASTER_KEY" -H 'Content-Type: application/json' \
     -d "{\"key\": \"$WORKER_KEY\", \"models\": [\"extractor\", \"fit-judge\", \"email-classifier\", \"writer\", \"embedder\"]}" \
     | sed -E 's/"key":"[^"]*"/"key":"(hidden)"/' | cut -c1-400
   ```

   `WORKER_KEY` is the value of `LLM_GATEWAY_KEY` in the app. The answer names the models the
   key may now call. Run on 2026-11-29 against LiteLLM 1.108.5: the endpoint and its body are
   right. The answer also repeats the key in full, which is why the command hides it: without
   that, the key is on the screen and in whatever the screen is copied to.
4. See that the alias answers, from the worker's own key, before switching anything on:

   ```sh
   docker run --rm --network coolify curlimages/curl -sS http://litellm:4000/v1/embeddings \
     -H "Authorization: Bearer $WORKER_KEY" -H 'Content-Type: application/json' \
     -d '{"model": "embedder", "input": ["hello"], "dimensions": 1536}' | cut -c1-300
   ```

   The answer starts with `{"object":"list"` or `{"model":` and holds a list of numbers. An
   error naming the key means step 3 did not take; one naming OpenAI means step 2. Found on
   2026-11-29: OpenAI's 401, "You didn't provide an API key", is what comes back when the
   gateway's container has no key, and the check in step 2 shows it. With the key in the
   container the same call answered with the numbers.
5. Set the variable in the app and redeploy:

   | Variable | Value |
   | --- | --- |
   | `EMBEDDINGS_ENABLED` | `1` once step 4 has answered. `0`, the default, leaves what passed the filters in the order it was found |

6. Within 30 minutes **Operations** shows `ranking.rank` with `embedded` above zero in its
   counts on the first run and near zero afterwards: a posting is embedded once, for everyone,
   and again only when its text changes. Seen on 2026-11-30: the first run after the flag
   compared the board postings with the tracks, and that evening's runs showed `embedded: 0`.

The migration of this deploy adds columns to `profiles_profile` and `profiles_track`, each empty
or with a constant default, and checks that the `vector` extension is installed. If it stops
with "extension vector is not installed", run the bootstrap again (section 1): it installs the
extension in the `jobseeker` database without touching any data.

### 9.9 Judging and the score

No variable and no new alias: judging uses `extractor` and `fit-judge`, which the worker's key
has allowed since 7.3. It therefore starts with the deploy, for every member who has an active
track, and does not wait for the embeddings of 9.8: without them the same postings are judged
newest first instead of closest first. These are paid calls, bounded by each person's daily
number and by the budget of the worker's key. `ranking.rank` judges, for each member, the postings closest to their
tracks, up to the number set in **Settings → Ranking** (20 a day by default). Each posting is
read once for everyone (one call) and judged once per person (one call); the rest wait their
turn and are judged on later days.

What to expect in **Operations**, in the counts of `ranking.rank`: `judged` climbs to each
person's daily number and stops; `not_evaluated` counts postings set aside with a reason (an
aggregator's snippet is never judged; a model failure is retried at the next run, a refusal is
not).

A person with no active track has nothing judged: each posting that comes up is set aside as
`no_tracks` and judged once a track exists. Seen on 2026-11-29: two runs set forty postings
aside each, and the run after the member's tracks were saved judged the first six, every
call ending `ok`.

When `judged` stays at zero, this says why, in counts and reason codes and nothing of a
posting's text or a person's evidence:

```sh
docker exec $(docker ps -qf name=worker-) entrypoint manage shell --no-imports -c "from collections import Counter
from apps.accounts.models import User
from apps.experience.models import ExperienceBullet
from apps.llm.models import LlmCall
from apps.operations.models import TaskRun
from apps.profiles.models import Track
from apps.ranking.models import PostingScore
from apps.tenancy.context import tenant_context
for run in TaskRun.objects.filter(name='ranking.rank').order_by('-started_at')[:3]: print(run.started_at.strftime('%m-%d %H:%M'), run.outcome, run.counts)
for u in User.objects.exclude(role='demo').order_by('pk'):
    with tenant_context(u.pk):
        s = PostingScore.objects.all()
        print('user', u.pk, '| active tracks', Track.objects.filter(active=True).count(), '| bullets', ExperienceBullet.objects.count(), '| postings', s.count(), '| ruled out', s.filter(eliminated=True).count(), '| stages', dict(Counter(s.filter(eliminated=False).values_list('stage', flat=True))), '| set aside', dict(Counter(s.exclude(not_evaluated='').values_list('not_evaluated', flat=True))))
        print('   why ruled out', dict(Counter(e.get('reason') for row in s.filter(eliminated=True).values_list('eliminations', flat=True) for e in row)))
        print('   model calls', dict(Counter(LlmCall.objects.values_list('task', 'outcome'))))
"
```

The plainest reason is that the day's allowance is used up: judging starts again by itself as
the 24 hours pass. This says so for each member, with when the next turn comes back:

```sh
docker exec $(docker ps -qf name=worker-) entrypoint manage shell --no-imports -c "from datetime import timedelta
from django.utils import timezone
from apps.accounts.models import User
from apps.ranking.models import PostingScore
from apps.ranking.pipeline import load_person
from apps.tenancy.context import tenant_context
now = timezone.now()
for u in User.objects.exclude(role='demo').order_by('pk'):
    with tenant_context(u.pk):
        cap = load_person(u.pk).soft.judged_per_day
        times = list(PostingScore.objects.filter(judged_at__gte=now - timedelta(days=1)).order_by('judged_at').values_list('judged_at', flat=True))
        back = (times[len(times) - cap] + timedelta(days=1)).strftime('%m-%d %H:%M UTC') if cap and len(times) >= cap else 'now'
        print('user', u.pk, '| a day', cap, '| judged in the last 24 hours', len(times), '| last judged', times[-1].strftime('%m-%d %H:%M UTC') if times else '-', '| next turn', back)
"
```

Seen on 2026-11-30: two runs in a row, at 19:34 and 20:04 UTC, judged nothing with postings
waiting. The command above said why: the member's twenty for the day had all been judged by
05:05 UTC. Before it was run, reading the code for a cause found a fault that gives the same
counts with allowance left. A posting that only its reading could rule out was let back in by
the first pass of every run and ruled out again by judging, for nothing; once the day's
allowance plus twenty of them were at the front of the queue, nothing behind was reached. A
test reproduces it and the first pass now filters on the reading too
([ADR 0035](../adr/0035-the-first-pass-filters-on-a-postings-reading-once-there-is-one.md)).
The server was not shown to have hit it.

Unfollowing a company, or deleting a search, takes its postings out of the feed and out of
the queue at once; the rows are kept and come back with the follow
([ADR 0028](../adr/0028-a-persons-lists-and-judging-hold-what-they-can-see-today.md)).

**Verify** after the first day with companies followed and an experience bank filled in:

1. `ranking.rank` shows `judged` above zero. (Seen: a member's twenty for the day judged by 2026-11-30.)
2. The gateway's budget moved by roughly what the `llm_calls` of the day add up to, and the
   second and later judging calls of a run read their prompt from the cache: on the worker,

   ```sh
   docker exec $(docker ps -qf name=worker-) entrypoint manage shell -c "from apps.accounts.models import User; from apps.llm.models import LlmCall; from apps.tenancy.context import tenant_context
   for u in User.objects.exclude(role='demo'):
       with tenant_context(u.pk): print(u.pk, list(LlmCall.objects.filter(task='fit-judge').order_by('-id').values_list('outcome','input_tokens','cache_read_input_tokens')[:5]))"
   ```

   A cache read of zero on every call means the rubric and the evidence together are shorter
   than the model's minimum for caching, which is fine and only costs a little more.
3. Scores are reproducible. Run it twice and compare; it asks no model and notifies nobody:

   ```sh
   docker exec $(docker ps -qf name=worker-) entrypoint manage rank_stored | sha256sum
   docker exec $(docker ps -qf name=worker-) entrypoint manage rank_stored | sha256sum
   ```

   The two lines are the same. Run it once something is judged: with nothing judged the
   output is the one line `0 score(s) recomputed`, and two equal hashes of that show nothing
   (seen on 2026-11-29). Seen on 2026-11-30 with thirteen scores: the two hashes were equal. (Twenty had been judged: seven lost their score when the member hid their company, which rules its postings out with the reason `hidden_company`.) After changing a weight in Settings, `rank_stored` is also how the
   new scores appear at once instead of at the next judging. The same holds after deploying a
   change to how a component is computed, such as a remote job no longer scoring its commute
   ([ADR 0051](../adr/0051-a-remote-job-has-no-commute-to-score.md)).

### 9.10 The feed

No variable. The commit carries a migration that adds two columns to the scores table, both
with a default, and one new per-user table.

The **Feed** page lists, for the person signed in, what was ranked, what is not judged yet and
why, and what their filters ruled out and on which fact. A posting can be saved to the board,
set aside (since 12.8; a thumb before it), or its company hidden. The companies a person hid are listed at the top of
**Ruled out**, each with **Show again**, which gives its postings back at once with the scores
they had ([ADR 0037](../adr/0037-a-company-shown-again-has-its-postings-back-at-once.md)).
**Waiting for you** asks for the office of a company whose office nobody could locate; an
office given there is the company's for every member
([ADR 0023](../adr/0023-the-feed-and-what-a-person-can-do-with-a-posting.md)).

A company cannot be deleted in the admin, only switched off (**Active**): other people's rows
point at it.

**Verify** once `ranking.rank` has judged something (9.9):

1. **Feed → Ranked** shows postings with a score, and **Why it is here** opens the parts of the
   score, which add up to it, and the verdict on each requirement. Seen on 2026-12-04.
2. **Ruled out** names a filter and a fact on every row. If one filter accounts for nearly all of
   them, it is set too tight in **Settings**.
3. **Save to board** puts the posting on the board as *Saved*; the application's page shows the
   posting's text. Seen on 2026-12-04, on the applications analysed in 10.3.
4. As the demo account the feed is empty and offers nothing to press.
5. **Hide this company** on a ranked posting moves the company's postings to **Ruled out** at
   once, and the company is listed at the top of that view. **Show again** puts them back
   where they were, scores included, without waiting for a ranking run.

### 9.11 Calibration: labels and the evaluation

No variable. The commit carries a migration that adds one per-user table.

**Labelling** is done in the app: **Feed → Label a sample**. The page shows postings from
three places (ranked, waiting, ruled out by a filter) mixed together, and nothing of what the
ranking made of them. Thirty to fifty labels are what the plan asks for; each takes a fit from
1 to 5 and, where the posting was read, a yes, partly or no on each thing it requires.

**The evaluation** runs inside the worker's container, which is where the gateway is reachable.
Every run with `--run` makes real, paid model calls. Without `--run` a command only prints what
it would send.

1. The commands work, on the made-up set the image carries (seen on the server on 2026-12-02).
   This sends nothing:

   ```sh
   docker exec $(docker ps -qf name=worker-) entrypoint manage eval_ranking --set evals/ranking/synthetic-v1.json
   docker exec $(docker ps -qf name=worker-) entrypoint manage eval_extraction --set evals/extraction/synthetic-v1.json
   ```

   Each prints the number of cases and of calls, and `Nothing was sent.`
2. A real run on the made-up sets: at most 24 calls for the first and 8 for the second. This is
   the cheapest way to see what a call costs here. Seen on 2026-12-02: 16 and 8 calls, about
   US$0.16 and US$0.05 as estimated, no case failed.

   ```sh
   docker exec $(docker ps -qf name=worker-) entrypoint manage eval_ranking --set evals/ranking/synthetic-v1.json --repeats 1 --run
   docker exec $(docker ps -qf name=worker-) entrypoint manage eval_extraction --set evals/extraction/synthetic-v1.json --repeats 1 --run
   ```

   Each prints its calls, tokens and estimated cost, the model that answered, and four (or
   three) numbers with an interval. Twelve cases decide nothing; the intervals say so.
3. Once the sample is labelled, freeze it. The file holds the labelled postings, the experience
   bank and the ranking settings of the instance's owner: keep it out of the repository.

   ```sh
   docker exec $(docker ps -qf name=worker-) entrypoint manage freeze_labels --owner --name v1 > ~/labels-v1.json
   ```

   `--owner` needs exactly one owner on the instance. With more than one, or when the labels are
   a member's, name the account with `--user-id <id>` instead. When it refuses, the file is left
   empty, and `eval_ranking` then says the set is empty.

   Add `--with-home` to include the home's coordinates, so that the commute is scored as it is
   in the app. Without it, the distance from home is left out of every score in the run.
4. See what the full run would send, then try three cases, then run it and keep the result:

   ```sh
   docker exec -i $(docker ps -qf name=worker-) entrypoint manage eval_ranking --set - < ~/labels-v1.json
   docker exec -i $(docker ps -qf name=worker-) entrypoint manage eval_ranking --set - --limit 3 --repeats 1 --run < ~/labels-v1.json
   docker exec -i $(docker ps -qf name=worker-) entrypoint manage eval_ranking --set - --run --json < ~/labels-v1.json > ~/run-v1.json
   ```

   The trial takes its cases from each stratum in turn, judged first, since a case a filter
   rules out makes no call. It prints its calls and their cost: the full run costs at most that
   cost per call times the "at most N model call(s)" the plan printed. The kept file has numbers
   and ids only. Seen on 2026-12-02, a first full run of 30 cases: 90 calls, about US$3.30
   estimated. Real postings are longer than the made-up ones: a call cost about three times as
   much.

**Comparing a cheaper model** needs an alias for it, and an alias needs three things
(section 7.3): an entry in `infra/litellm/config.yaml`, the provider's key in the gateway's own
resource, and the worker's key allowed to call it. Then, with the threshold chosen first:

```sh
docker exec -i $(docker ps -qf name=worker-) entrypoint manage eval_ranking --set - --run --variant candidate:fit-judge=the-new-alias --max-drop 0.05 < ~/labels-v1.json
```

`the-new-alias` is the name given to the entry in the gateway's configuration. The run ends
with a decision for the candidate: the current model stays unless every interval excludes a
drop larger than the threshold
([ADR 0024](../adr/0024-calibration-labels-frozen-sets-and-the-evaluation.md)).

### 9.12 Email and browser notifications (need a mail account and a key pair)

Two more channels beside Telegram. Each is off until its variables are set, and a notification
waits for a channel that cannot send yet. The commit carries a migration that changes no
table: it only records two new kinds of channel.

| Variable | Value |
| --- | --- |
| `SMTP_HOST` | The mail server to send through, such as `smtp.example.org`. Empty: no email |
| `SMTP_PORT` | `587` by default. `465` together with `SMTP_SSL` |
| `SMTP_USER` | The account's login |
| `SMTP_PASSWORD` | Its password, or an app password where the provider has them |
| `SMTP_SSL` | `1` only for a server that wants TLS from the first byte (port 465). Otherwise STARTTLS is used |
| `EMAIL_FROM` | The sender's address. Defaults to `SMTP_USER` |
| `VAPID_PUBLIC_KEY` | The public half of the pair made below. Empty: no browser notifications |
| `VAPID_PRIVATE_KEY` | The private half |
| `VAPID_SUBJECT` | `mailto:` and an address a push service may write to about this server |

**Email.**

1. Set the `SMTP_` variables and redeploy.
2. **Settings → Email → Turn email on**, then **Send a test**. It arrives at the address you
   sign in with, outside quiet hours, as plain text. Seen on 2026-12-04: the daily digest
   (9.13) arrived that way.
3. **Verify** a wrong password is visible: in **Operations**, `notifications.deliver` shows
   `failed` or `waiting` above zero, and the notification is still in the app.

**Browser notifications.** Not set up on the first instance (2026-12-04), by the owner's
choice: notifications reach the app, Telegram and email without them.

1. Make the key pair. It prints the two variables to set, and stores nothing:

   ```sh
   docker exec $(docker ps -qf name=worker-) entrypoint manage vapid_key
   ```

2. Set `VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY` and `VAPID_SUBJECT`, and redeploy. Keep the pair:
   a new one means every browser has to turn notifications on again.
3. **Verify**: **Settings → This browser → Turn on in this browser**. The browser asks for
   permission; then **Send a test** shows a notification, and pressing it opens the app. On an
   iPhone or iPad the app has to be added to the Home Screen first and opened from there.
4. **Verify** the pair is one: in **Operations**, the counts of `notifications.deliver` do not
   show `webpush_misconfigured`. If they do, the two keys are not the two halves of one pair,
   or one is missing.

A browser's subscription names the address pushes are sent to. Only addresses on the push
services of Chrome, Firefox, Safari and Edge are accepted
([ADR 0025](../adr/0025-email-and-browser-notifications.md)).

### 9.13 The daily digest and the instant alert

No variable and no migration. The scheduler gains one task, `notifications.send_digests`, every
fifteen minutes.

Each person's digest goes once a day, from the hour set in **Settings → Notifications → Daily
summary** (eight by default, on their own clock): up to five postings judged since the last
digest, what is due on their board, and the interviews of the next seven days. A day with
nothing to say sends nothing. It is an ordinary notification: in the app, and on every channel
that is on (7.4, 9.12), outside quiet hours.

**Strong matches** in the same place is empty by default: nothing is announced at once until a
score is set there ([ADR 0026](../adr/0026-the-daily-digest-and-the-instant-alert.md)).

**Verify** on the first morning after the deploy:

1. **Operations** lists `notifications.send_digests`, and its last run's counts show one of
   `sent`, `nothing`, `not_yet`, `already` or `off` for each member.
2. With something due on the board or a posting judged the day before, the digest is in
   **Notifications** soon after the hour, and arrives on each channel that is on. That is the
   plan's acceptance for this phase: the digest on all three channels, once 7.4 and 9.12 are
   set up. Seen on 2026-12-04: the digest arrived by Telegram and by email at the hour set,
   five judged postings with their scores and the feed's address. The third channel waits on
   browser notifications (9.12).
3. Set **Strong matches** below the score of a posting waiting to be judged; after the next
   `ranking.rank` run that judges one at or above it, "A strong match" arrives once.

### 9.14 Left over from Phase 1: the daily upkeep

`operations.housekeeping` was scheduled every 24 hours counted from when the scheduler started,
and the scheduler starts again at every deploy. It now runs at 09:15 UTC each day, whenever the
scheduler was last started ([ADR 0027](../adr/0027-a-daily-task-runs-at-a-time-of-day.md)).

Found on 2026-11-29, hours after this was deployed and before its first 09:15: **Operations**
showed the task as overdue, with no success ever. It had not completed once since Phase 1 went
live. It stays overdue until the first run.

The morning after the deploy, **Operations** shows `operations.housekeeping` with a
successful run from that morning. Seen on 2026-11-30: the 09:15 run ended `ok`, the first one
ever. Its earlier runs, if any, can be read on the server:

```sh
docker exec $(docker ps -qf name=api-) entrypoint manage shell -c "from apps.operations.models import TaskRun; print(list(TaskRun.objects.filter(name='operations.housekeeping').order_by('-started_at').values_list('started_at', 'outcome')[:5]))"
```

An empty list means it never had.

## 10. Phase 3: application help

**Status on 2026-12-02: deployed on 2026-11-30, and the phase's acceptance passed (10.1 and
10.5).** Analyses, a tailored CV and a cover letter were made on the server. Steps still marked
**verify** have not been checked there. Phase 3 adds no service to the compose file; the worker
makes the PDFs.

| Section | What it turns on | What it needs from you |
| --- | --- | --- |
| 10.1 | Making a PDF in the image | Nothing: the image carries the renderer and the fonts |
| 10.2 | The consistency audit | Two documents read into the bank (9.2), or one and the bank |
| 10.3 | The analysis of an application's posting | The gateway of 7.3; an active track |
| 10.4 | Tailored CVs | Your details in **Settings → CV details**; the gateway of 7.3 |
| 10.5 | The phase's acceptance: a CV for a real posting | A real posting on the board |
| 10.6 | Screening answers | Nothing new |
| 10.7 | Cover letters | The gateway of 7.3; an analysed posting |
| 10.8 | Measuring the CV writer | Paid model calls, only with `--run` |

Before deploying a commit that carries a migration, run a backup by hand (section 6.2), as in
9.1. Each Phase 3 migration only adds a table, and its commit message says so.

### 10.1 The PDF renderer

The image now carries WeasyPrint's libraries (Pango, HarfBuzz) and the CV's fonts (Carlito, with
DejaVu for any character Carlito lacks): about 21 MB of system packages, plus WeasyPrint's
Python packages. A CV is laid out by the worker only; the api never renders.

Seen on the server on 2026-12-02: two pages in each language, the two fonts, the text layer
matching, `OK`. That image printed `Fontconfig error: No writable cache directories` for each
font lookup, because no font cache had been built and the app user can write none. The image
built after that still printed it on 2026-12-04, a hundred times a run, with a cache in place:
the server's build kept the font directories' times only to the second, fontconfig took the
cache as stale, and it had nowhere to build another. The app user now has a cache directory of
its own, so fontconfig builds one there once per container: seen on the server the same day,
`OK` and no error. Run after a deploy that changes the image; the second line counts the
errors and must print `0`:

```sh
docker exec $(docker ps -qf name=worker-) entrypoint manage check_cv_pdf 2>&1 | grep -v 'Fontconfig error'
docker exec $(docker ps -qf name=worker-) entrypoint manage check_cv_pdf 2>&1 | grep -c 'Fontconfig error'
```

It lays out a made-up CV in English and in French that is too long on purpose, and ends with `OK`
when each fits in two pages by dropping its lowest-priority bullets, uses Carlito, carries no
image, and has a text layer that reads back exactly as printed. It touches no database and calls
nothing outside. The same check runs locally with `make pdf-check`, and in CI, against a fresh
image: `infra/pdf-check.sh` first cuts the font directories' times to the second, as the
server's build did, and fails on any fontconfig error.

### 10.2 The consistency audit

Migration: one new per-user table (`experience_auditmark`). No server step, and no model call:
the audit is worked out in code from the bank and the readings already stored.

**Verify** on the server, as a member who has read at least one document into the bank
(**Experience → Read a document**, 9.2): the **Experience** page opens with **Do your sources
agree?**, naming each source compared. Every role whose title, start or end differs between two
sources is listed with each source's value. Correct one in the bank: it disappears. Tick another:
it stays ticked after a reload. With only the bank as a source, the card is not shown.

Seen on 2026-12-04: the card named the bank and one CV, and said they agree on every role's
title and dates. Correcting and ticking were not exercised, since nothing differed.

### 10.3 The analysis of an application's posting

Migration: one new per-user table (`cv_postinganalysis`). It uses the gateway of 7.3 through the
`extractor` and `fit-judge` aliases, which the worker's key already allows: no key change. The
worker task that makes the calls (`cv.analyse_posting`) runs under a seven-minute limit.

**Verify** on the server, as a member with an active track and a bank:

1. Open an application saved from the feed whose posting was judged, and press **Read the posting
   against my bank** on **The posting against your bank**. Within seconds it shows coverage,
   each requirement with its verdict and the bullets it rests on, the gaps, and the tools in and
   not in the bank, marked "from the feed's reading": no model call was made for it. Seen on
   2026-12-04 for two applications saved from the feed.
2. Open an application captured by pasting a posting, and ask the same. It takes up to a few
   minutes (two calls) and then shows the same parts, "judged against" the track with no "from
   the feed's reading". Seen on 2026-12-04.
3. Without the gateway, the card says the model is not set up, and the application is unchanged.

### 10.4 Tailored CVs

Migration: three new per-user tables (`cv_cvdetails`, `cv_cvbuild`, `cv_cvline`). The rewrites
use the `writer` alias, which the worker's key already allows (7.3): no key change. The worker
proposes the rewrites (`cv.propose_rewrites`, up to five minutes) and makes the PDF
(`cv.render_build`). How a line is checked is in
[ADR 0032](../adr/0032-a-tailored-cv-is-held-to-its-sources-in-code.md).

**Verify** on the server, as a member:

1. **Settings → CV details**: your name, city, email, phone, links and languages. Nothing else
   about you: a CV that mentions a birth date, an age or a marital status is not made.
2. On an application whose posting was read (10.3), **Tailored CV → Start a tailored CV**. The
   review page opens and, within a minute or two, shows each chosen bullet with the proposed
   rewrite as a diff. A rewrite that claims more than its bullets is marked with the reason, and
   its **Use the rewrite** is disabled. Seen by 2026-12-06: eighteen lines, one rewrite marked
   "It names something your bullets do not", with its button disabled.
3. Decide every line, then **Make the PDF**. Within seconds the page says **On file** with the
   page count and a link to the PDF, and the PDF is listed under the application's **Documents
   sent**. Seen by 2026-12-06: two pages, text layer checked.
4. Without the gateway, step 2 still opens the review, with every line in your own words and the
   reason shown.

If the review says "The model's answer was cut off", open the writer's call in **AI usage**. Its
output limit is 16,000 tokens, and thinking counts toward it, so at effort `xhigh` or `max` the
thinking can use the whole limit before the answer starts. Seen on 2026-12-04 with the writer set
to `candidate-sonnet` at `max`: 16,000 tokens in 106 seconds, nothing usable. The same CV then
fit at `xhigh`. Lower the writer's effort and start a new CV. Cover letters use the same task.
**AI usage** warns beside `xhigh` and `max`, in a task's settings and when trying a call on
another model.

### 10.5 The phase's acceptance: a CV for a real posting

The plan's acceptance: a CV built for a real posting in which every bullet traces to the bank,
no evidence level rises, the PDF is two pages and its text layer matches.

1. 10.1 ended with `OK` on this deploy.
2. Save a real posting to the board from the feed, or capture one (Phase 1). On its application,
   read the posting against your bank (10.3).
3. Build the CV (10.4), keeping or using whatever you would really send, and make the PDF.
4. Passed on the server on 2026-12-02, for a CV filed the day before: every line `OK`, two
   pages, the text layer matching. On the server, replacing the address with the one you sign
   in with:

   ```sh
   docker exec $(docker ps -qf name=worker-) entrypoint manage check_cv_build --email <your sign-in address>
   ```

   It reads your latest CV on file and prints one line per line of the CV: its evidence level,
   whether it is a rewrite or your own words, the bank bullets it comes from, and `OK`, or the
   problem. A rewrite is checked again with every rule; a line in your own words must be the
   bullets' words exactly; each bullet must still be in the bank with the same words and level.
   Then it reads the PDF: `pdf: 2 page(s)` (or 1) and `pdf: text layer matches`. It ends with
   `OK`, or with each problem and an error. It reads only.
5. Open the PDF and read it as an employer would. The skills line lists only skills tagged on the
   bullets shown.

### 10.6 Screening answers

Migration: one new per-user table (`cv_answer`). No server step and no model call: the answers
are the person's own words.

**Verify** on the server: **Settings → Screening answers**, add an answer of each kind you use;
each application then lists them under **Screening answers**, the posting's language first, with
a **Copy** button. Seen on 2026-12-04 with one English answer (salary expectation); the
language order was not exercised. With no answers, an application shows none, and nothing else
depends on them.

### 10.7 Cover letters

Migration: one new per-user table (`cv_coverletter`). The draft uses the `writer` alias (no key
change); the worker drafts it (`cv.draft_letter`) and makes its PDF (`cv.render_letter`). How
sentences are flagged is in [ADR 0033](../adr/0033-cover-letters-are-flagged-not-refused.md).

**Verify** on the server, on an application whose posting was read (10.3):

1. **Cover letter → Draft a cover letter**. Within a minute or two the letter page shows the
   draft, the bullets it may rest on, and any sentence that says more than they do, with why.
2. Edit the letter and **Save and check again**: the flags follow the new text.
3. **Make the PDF** is enabled once nothing is flagged, or once you tick that you stand by each
   flagged sentence. The PDF is one page, and is listed under the application's documents.

   Steps 1 to 3 seen by 2026-12-07, once the account had credit again (12.3).
4. Without the gateway, the page says so and the letter is yours to write; it is checked the same
   way.

### 10.8 Measuring the CV writer

`manage.py eval_rewriting` asks the writer to rewrite the bullets of a made-up set and grades
every line with the app's own checks ([ADR 0034](../adr/0034-the-cv-writer-is-measured-with-the-apps-own-checks.md)).
Without `--run` it prints what it would send and sends nothing:

```sh
docker exec $(docker ps -qf name=worker-) entrypoint manage eval_rewriting --set evals/rewriting/synthetic-v1.json
```

Its first line names the model and effort the calls will ask: the writer's, as set in **AI usage**
(12.3), unless `--writer` names another alias to compare.

**Verify** that it ends with `Nothing was sent.` With `--run` it makes twelve paid calls (four
cases, three repeats) and prints the share of lines that may stand, the share that claim more
than their sources, the bullets left without a proposal, and each problem with its count. That
run is yours to decide; nothing in the deploy needs it.

Seen on 2026-12-07, both at effort `xhigh`: `candidate-sonnet` and `writer` each had 36 of 36
lines that may stand, none over-claiming and no bullet without a proposal. They differed in how
much they rewrote: `candidate-sonnet` returned 24 of 36 lines unchanged, `writer` 17.

## 11. Phase 4: email reading

**Status on 2026-12-01: written, not deployed.** Every step below is marked **verify** until it
has been run on the server. Phase 4 adds one service to the compose file, `mail-reader`: the
only one that can open a stored mailbox password, and the only one that talks to a mail server
([ADR 0038](../adr/0038-mailbox-passwords-are-sealed-for-the-mail-reader-alone.md)).

| Section | What it turns on | What it needs from you |
| --- | --- | --- |
| 11.1 | The mail reader and the key that seals mailbox passwords | A file on the server, then one variable |
| 11.2 | Connecting a mailbox | An app password from Zoho or Google |
| 11.3 | Fetching mail from the senders on the list | Nothing: it starts once a mailbox is connected |
| 11.4 | Reading each message with the model | The gateway of 7.3; one paid call per message |
| 11.5 | The inbox: proposals, and approving them | Nothing new |
| 11.6 | Other senders: suggested, approved, added by hand | Your yes, per mailbox |
| 11.7 | The phase's acceptance: `mail_replay` | Your own saved emails, for the real set; paid calls |

Before deploying a commit that carries a migration, run a backup by hand (section 6.2), as in
9.1. Each Phase 4 migration only adds a table, and its commit message says so.

### 11.1 The mail reader and its key

A mailbox password is sealed by the api with a public key and opened only by `mail-reader`,
which holds the private key as a file mounted into it alone. Coolify gives every variable to
every service (ADR 0013), so the private key must never be a variable: a service that sees it
as one refuses to start (`mail.E001`), and so does any service other than `mail-reader` that has
the file (`mail.E002`).

| Variable | Value |
| --- | --- |
| `MAIL_SEAL_PUBLIC_KEY` | What `mail_key` prints in step 3. Empty: no mailbox can be connected, and nothing else changes |

1. **Verify**, before deploying: make the private key on the server, readable only by the
   containers' user (uid 999). It is 32 random bytes in base64 and is never printed:

   ```sh
   sudo install -d -m 700 -o 999 -g 999 /data/job-seeker/mail-key
   sudo sh -c 'umask 077; openssl rand -base64 32 > /data/job-seeker/mail-key/private_key'
   sudo chown 999:999 /data/job-seeker/mail-key/private_key
   sudo chmod 400 /data/job-seeker/mail-key/private_key
   ```

2. Deploy. The directory is mounted, not the file, so a deploy before step 1 starts the mail
   reader with no key instead of failing; do step 1 and redeploy.
3. **Verify**: print the public half and set it as `MAIL_SEAL_PUBLIC_KEY`, then redeploy:

   ```sh
   docker exec -e SERVICE_NAME=mail-reader $(docker ps -qf name=mail-reader-) entrypoint manage mail_key
   ```

   `SERVICE_NAME` is needed: `entrypoint manage` does not set it, the app then takes itself for
   the api, and the check that keeps the key out of the api refuses to start (`mail.E002`). Seen
   on 2026-12-08. Run again after the redeploy, it ends with `The variable already set matches.`
4. **Verify** the api cannot open a password: this prints `0`, and then an error that the
   directory does not exist.

   ```sh
   docker exec $(docker ps -qf name=api-) sh -c 'env | grep -c MAIL_SEAL_PRIVATE; ls /run/secrets/mail'
   ```

Keep the key file with the server's other secrets. A new key means every connected mailbox has
to be given its app password again: what was sealed with the old one no longer opens, and the
account says so.

Seen on 2026-12-08, all four steps. The first deploy had come before step 1, so the directory
existed, empty and owned by root; step 1 fixed its owner. The key may also be made elsewhere and
kept in a password manager, then typed in with `read -rs`: it must be 32 random bytes in base64
(`openssl rand -base64 32`), which a password generator does not make. A
`MAIL_SEAL_PUBLIC_KEY` that is not the key's public half keeps the mail reader restarting
(`mail.E004`), so `mail_key` cannot be run in it: run it in a container of its own, with the
key mounted and that variable left out:

```sh
docker run --rm -e SERVICE_NAME=mail-reader -e DJANGO_SECRET_KEY=mail-key \
  -e DATABASE_URL=postgres://none@localhost/none \
  -e MAIL_SEAL_PRIVATE_KEY_FILE=/run/secrets/mail/private_key \
  -v /data/job-seeker/mail-key:/run/secrets/mail:ro \
  "$(docker inspect -f '{{.Config.Image}}' $(docker ps -aqf name=mail-reader-))" manage mail_key
```

### 11.2 Connecting a mailbox

**Settings → Email reading.** Pick the provider, give the address and an app password, and the
mail reader logs in once to check it. Nothing is read yet in this step: it opens each folder
read-only and logs out.

- **Zoho Mail.** Turn on IMAP access in Zoho Mail's settings (Mail Accounts). With two-factor
  authentication on, make an application-specific password in the Zoho account's security
  settings. A paid organisation on its own domain uses `imappro.zoho.com`, a personal or free
  account `imap.zoho.com`. Zoho runs other data centres with other host names; only those two
  are on the list the mail reader connects to. If your Zoho settings (Mail Accounts → server
  details) show another host, it has to be added in the code first.
- **Gmail.** An app password needs 2-Step Verification on the Google Account; make one at
  `myaccount.google.com/apppasswords`. A work or school account, or one with Advanced
  Protection, may not offer them.

1. **Verify**: the account shows **Connected** within a minute. A wrong password shows
   **Failed** with the reason in words; enter a new one with **Change password**.
   Seen on 2026-12-08 for a Zoho mailbox.
2. **Verify** nothing was marked as read: a message unread in the mailbox before connecting is
   still unread after.
   Seen on 2026-12-08.
3. **Verify**: a folder name the server does not have shows **Failed** with "A folder to read
   does not exist in this mailbox." **Change folders** takes the corrected list, and the account
   shows **Connected** again within a minute. The inbox is `INBOX` on every IMAP server, whatever
   name a mail app shows for it in another language.
   Seen on 2026-12-08: a Zoho mailbox Failed on the inbox's name in another language, and was
   Connected again with the corrected list.

### 11.3 Fetching

The scheduler gains `mailbox.poll`, every 15 minutes, which runs in the mail reader. It asks
each mailbox for the last 90 days of mail from the senders on the person's list, checks each
sender exactly, and stores what it has not stored before, at most 100 messages a run. The list
is the application systems, scheduling and test sites shipped in `apps/mail/senders.py`, plus
the domains of the companies applied to and followed: the catalog's `email_domains` and site,
and the address of each contact recorded on an application
([ADR 0039](../adr/0039-what-mail-is-read.md)). Nothing else in the mailbox is fetched.

1. **Verify**: **Settings → Email reading** shows "Looking back over the last 90 days: N
   messages so far", and then "N messages read from the last 90 days and since". A large
   mailbox takes several runs.
   Seen on 2026-12-08: 11 messages, from INBOX and a second folder.
2. **Verify** in **Operations** that `mailbox.poll` runs every 15 minutes with `failed` at 0.
   Seen on 2026-12-08: 94 runs, 0 failed.
3. **Verify** what was stored and why, without any address or subject: per person, each
   mailbox's state, the reasons its messages were let in, and how many were too large to read.

   ```sh
   docker exec $(docker ps -qf name=worker-) entrypoint manage shell --no-imports -c "
   from collections import Counter
   from apps.accounts.models import User
   from apps.tenancy.context import tenant_context
   from apps.mail.models import MailAccount, MailMessage
   for user_id in User.objects.exclude(role='demo').values_list('pk', flat=True):
       with tenant_context(user_id):
           boxes = list(MailAccount.objects.values_list('status', 'last_error', 'backfill_done_at'))
           if not boxes:
               continue
           why = Counter(MailMessage.objects.values_list('admitted_because', flat=True))
           kept = Counter(MailMessage.objects.values_list('outcome', flat=True))
           print('user', user_id, '|', boxes, '|', dict(why), '|', dict(kept))
   "
   ```

4. **Verify** nothing was marked as read, again, after the first runs.

A company's mail is read only once the app knows its domain. For a company in the catalog with
no `email_domains` and no site, add the domain in the admin (9.5); for one you applied to that
is not in the catalog, record the recruiter as a contact on the application.

### 11.4 Reading each message

The worker reads each fetched message with the `email-classifier` alias, which the worker's key
already may call (7.3): one call per message, newest first. Reading email has a daily limit of
its own, 40 messages per person in any 24 hours unless the owner changes it (12.5), inside
`LLM_DAILY_CALLS_PER_USER`, so a full look back never uses the day's calls the feed needs; a
long backfill is read over several days. The model
names one of
seven kinds (application received, rejection, interview invitation, take-home, availability
request, offer, other) with the employer, the role and any dates, each with the message's own
words; code keeps only what those words support
([ADR 0040](../adr/0040-a-message-is-read-into-one-kind-with-its-own-words.md)). A message the
model could not read (no gateway, the day's allowance used, a failed call) waits and is tried
again by `mail.read_waiting`, every 30 minutes. Nothing here changes an application.

1. **Verify** in **Operations** that `mail.read_waiting` runs every 30 minutes.
2. **Verify** what was read, without any text: per person, the readings by status and by kind,
   and why the ones not read were not.
   Seen on 2026-12-08 on **AI usage → Reading an email** instead: 11 calls, all answered.

   ```sh
   docker exec $(docker ps -qf name=worker-) entrypoint manage shell --no-imports -c "
   from collections import Counter
   from apps.accounts.models import User
   from apps.tenancy.context import tenant_context
   from apps.mail.models import MailMessage, MailReading
   for user_id in User.objects.exclude(role='demo').values_list('pk', flat=True):
       with tenant_context(user_id):
           total = MailMessage.objects.count()
           if not total:
               continue
           status = Counter(MailReading.objects.values_list('status', flat=True))
           kinds = Counter(MailReading.objects.filter(status='read').values_list('kind', flat=True))
           why = Counter(MailReading.objects.exclude(not_evaluated='').values_list('not_evaluated', flat=True))
           print('user', user_id, '| messages', total, '|', dict(status), '|', dict(kinds), '|', dict(why))
   "
   ```

### 11.5 The inbox

Once a message's reading is settled, it gets a proposal: which application it is about, and what
approving would change ([ADR 0041](../adr/0041-a-message-is-linked-and-proposed-never-applied.md)).
**Inbox**, in the top bar, lists them; nothing changes on the board until one is approved.

- **Linking.** An application whose company the sender writes from (its domain, or a contact's
  address) or whose company the email names, and whose role it names, is linked when it stands
  out. When several fit about as well, you pick. When none does, a new card is proposed, which
  is how an application made outside the app reaches the board.
- **What approving does.** Application received moves the card to Confirmed
  ([ADR 0054](../adr/0054-an-acknowledged-application-has-a-stage-of-its-own.md)), a request for
  your availability to Recruiter, an invitation or a take-home to Interviews, an offer to Offer,
  and a rejection closes it as Rejected on the email's date. A card never moves backwards, and a
  closed card only gets the email. The email is attached to the card as a `.eml` document.
- **Interview dates.** An invitation sets no date by itself: approving records an interview only
  on the date you enter or pick, and that date starts the 45-day clock.
- **Notifications.** While the last 90 days are being read, nothing is announced message by
  message; one notification says when they are read and how many proposals wait. After that,
  each new email that asks for something sends a notification with a link to it, and says
  whether the provider found it signed (DKIM) and from its domain (DMARC). Mail read as "other"
  waits in the inbox without a notification.

1. **Verify**: once the 90 days are read, a notification says how many proposals wait, and
   **Inbox** lists them, newest first, each with what it would change.
   Seen on 2026-12-08: one notification for 11 proposals, all then approved or dismissed.
2. **Verify** on one real email: open it from the inbox. Its text shows as plain text, the
   reading quotes the email's own words, and the signature line matches what your mail client
   shows for it. Approve it: the card moves (or closes), its timeline says "from an email you
   approved", and the email is among its documents.
   Seen on 2026-12-08: plain text, the reading's quotes from the email, DKIM and DMARC as
   checked by the mail host. Two rejections from one sender with one subject went each to its
   own application, told apart by the role in the text. An approved card shows the move or the
   close as Rejected on the email's date, and the email among its documents.
3. **Verify** nothing changed for the proposals you did not approve.

### 11.6 Other senders

A company that is on no list (an agency, a company not in the catalog) is read only once you
add it. **Settings → Email reading** takes a domain or one address under **Read mail from
another sender**. Or tick **Suggest other senders** on a mailbox: each run then reads the sender
and subject of the rest of that mailbox's last 90 days, never a body, and suggests the senders
that fixed rules say look like jobs (words such as "application", "interview", "candidature" in
the subject, or "careers", "talent", "recruiting" in the sender). No model is involved; only the
matching senders are kept, each with up to three subjects
([ADR 0042](../adr/0042-other-senders-are-suggested-by-rules-and-read-once-approved.md)).
**Read its mail** reads its last 90 days on the next run; **Not about jobs** never suggests it
again.

1. **Verify**, if you turn it on: after the next run, suggestions appear with the subjects that
   matched, and nothing from them is in the inbox until you approve one.
   Seen on 2026-12-08.
2. **Verify** an approved sender's mail reaches the inbox within the next two runs.

### 11.7 The phase's acceptance

`manage.py mail_replay` runs a set of messages through the sender list, the reading and the
linking in a new, temporary member account, compares each proposal with what the set expects,
and deletes the account and everything it owned
([ADR 0043](../adr/0043-the-acceptance-replays-a-set-in-a-clean-account.md)). Without `--run` it
prints the plan and creates nothing. It prints each message's key and what came of it, never
its text.

1. **Verify** the made-up set, whose messages carry the model's answers, so it costs nothing:

   ```sh
   docker exec $(docker ps -qf name=worker-) entrypoint manage mail_replay --set evals/mail/synthetic-v1.json --run
   ```

   It ends with `10 of 10 as expected.` and `OK`, the same-subject pair linked to two
   applications. Seen on 2026-12-08: `10 of 10 as expected.` and `OK`. With `--ask-model` added, the real model reads the nine messages it would let
   in (nine paid calls), which is a quick check of the classifier on made-up text.
2. **Verify** a real set: your own saved replies, kept in `private/mail/` on your machine and
   never committed. The set is sent over the SSH connection, so nothing is copied to the
   server's disk; each message is one paid call:

   ```sh
   ssh <server> 'docker exec -i $(docker ps -qf name=worker-) entrypoint manage mail_replay --set - --run' < private/mail/replay.json
   ```

   It must end with `OK`, including two messages with the same sender and subject that differ
   only by the role in their text. Seen on 2026-12-08: `3 of 3 as expected.` and `OK`, the
   same-sender pair linked each to its own application by the real model. A `MISMATCH` line says what came instead; the set is a
   person's judgement and may be the thing to correct.


## 12. After the phases

### 12.1 Judging a backlog faster

Judging takes the postings closest to a person's tracks first, up to the number set in
**Settings → Ranking** (20 a day by default, 100 at most). Each posting costs up to two model
calls: its reading, shared by everyone, and the person's verdict. A backlog of several hundred
therefore waits weeks. To clear it once, raise both limits for a few days, then set them back.
The feed's **Not judged yet** tab numbers each posting in line and says how far away its turn
is; a posting found only by Adzuna is never in line
([ADR 0017](../adr/0017-adzuna-is-discovery-only.md)).

1. See what is waiting and what a call costs here. On the worker; it prints ids and counts only:

   ```sh
   docker exec $(docker ps -qf name=worker-) entrypoint manage shell -c "from datetime import timedelta
   from django.db.models import Avg, Count, Sum
   from django.utils import timezone
   from apps.accounts.models import User
   from apps.llm.models import LlmCall
   from apps.ranking.judging import queue
   from apps.ranking.models import PostingScore, ScoreStage
   from apps.ranking.pipeline import within_reach
   from apps.tenancy.context import tenant_context
   for u in User.objects.exclude(role='demo'):
       with tenant_context(u.pk):
           seen = PostingScore.objects.filter(posting__closed_at__isnull=True, eliminated=False).filter(within_reach())
           print(u.pk, 'in line:', queue().count())
           print(u.pk, 'not judged, by source, snippet, reason:', list(seen.exclude(stage=ScoreStage.JUDGED).values_list('posting__source', 'posting__description_is_snippet', 'not_evaluated').annotate(n=Count('id')).order_by('-n')))
           print(u.pk, 'judged, by source:', list(seen.filter(stage=ScoreStage.JUDGED).values_list('posting__source').annotate(n=Count('id'))))
           since = timezone.now() - timedelta(days=7)
           print(u.pk, 'calls in 7 days, by task: count, average and total USD:', list(LlmCall.objects.filter(created_at__gte=since).values_list('task').annotate(n=Count('id'), avg=Avg('estimated_cost_usd'), total=Sum('estimated_cost_usd'))))"
   ```

   A posting in line costs about the average of an `extractor` call plus a `fit-judge` call;
   one that someone else's judging already read costs only the second.
2. Set the variable in the app and redeploy:

   | Variable | Value |
   | --- | --- |
   | `LLM_DAILY_CALLS_PER_USER` | Model calls per person in any 24 hours, every task together (100 when unset). Reading email takes up to 40 of them; a posting takes up to two. 300 leaves room for 100 postings a day. The owner's setting on **AI usage** overrides it (12.3), and each task can have a limit of its own inside it (12.5) |

   Then raise **Settings → Ranking → Postings judged a day** to the number wanted.
3. The gateway key's budget bounds everything (20 USD per 30 days, unless it was changed in
   7.3). Multiply what step 1 gave for a posting by the number in line, and raise the budget
   if it would not cover it:

   ```sh
   read -rs LITELLM_MASTER_KEY && read -rs WORKER_KEY
   docker run --rm --network coolify curlimages/curl -sS http://litellm:4000/key/update \
     -H "Authorization: Bearer $LITELLM_MASTER_KEY" -H 'Content-Type: application/json' \
     -d "{\"key\": \"$WORKER_KEY\", \"max_budget\": 60}" \
     | sed -E 's/"key":"[^"]*"/"key":"(hidden)"/' | cut -c1-400
   ```

   The answer repeats the key, which is why the command hides it.
4. **Verify** in **Operations** that `ranking.rank` judges more a day, and in the feed that the
   number in line falls. When it is low, set the variable and the daily number back.

### 12.2 Candidate models for judging

The gateway has two aliases no task uses: `candidate-sonnet` (Claude Sonnet 5.5) and
`candidate-haiku` (Claude Haiku 5.5) ([ADR 0044](../adr/0044-candidate-models-for-judging.md)).
They exist so that `eval_ranking` can compare them with the current model on the person's own
labels (9.11) before any task is moved.

1. Redeploy the gateway resource, so that it carries the new configuration. No new variable:
   both use the Anthropic key it already has.
2. Let the worker's key call them. The list replaces the one from 9.8:

   ```sh
   read -rs LITELLM_MASTER_KEY && read -rs WORKER_KEY
   docker run --rm --network coolify curlimages/curl -sS http://litellm:4000/key/update \
     -H "Authorization: Bearer $LITELLM_MASTER_KEY" -H 'Content-Type: application/json' \
     -d "{\"key\": \"$WORKER_KEY\", \"models\": [\"extractor\", \"fit-judge\", \"email-classifier\", \"writer\", \"embedder\", \"candidate-sonnet\", \"candidate-haiku\"]}" \
     | sed -E 's/"key":"[^"]*"/"key":"(hidden)"/' | cut -c1-400
   ```

3. **Verify** each answers, from the worker's key (two very small paid calls):

   ```sh
   for m in candidate-sonnet candidate-haiku; do
     docker run --rm --network coolify curlimages/curl -sS http://litellm:4000/v1/messages \
       -H "Authorization: Bearer $WORKER_KEY" -H 'Content-Type: application/json' \
       -d "{\"model\": \"$m\", \"max_tokens\": 256, \"messages\": [{\"role\": \"user\", \"content\": \"Reply with OK.\"}]}" | cut -c1-300; echo
   done
   ```

   Each answer ends its turn (`"stop_reason":"end_turn"`) and names the alias it was asked for,
   not the model behind it: the gateway does not say which model answered, and the app prices a
   call through its alias. An error naming the key means step 2 did not take; one saying the
   budget was exceeded means the key's budget is spent (raise it as in 12.1, step 3).
4. With a labelled and frozen set (9.11, steps 3 and 4), compare both at once. The threshold
   is fixed before the run:

   ```sh
   docker exec -i $(docker ps -qf name=worker-) entrypoint manage eval_ranking --set - --run --max-drop 0.05 \
     --variant sonnet:extractor=candidate-sonnet,fit-judge=candidate-sonnet \
     --variant haiku:extractor=candidate-haiku,fit-judge=candidate-haiku < ~/labels-v1.json
   ```

   Without `--run` it prints the calls it would make. The report gives each candidate's numbers
   beside the current model's, its cost, and a decision, and keeps the decision for the app:
   **AI usage → a task → Settings** shows it when that model is chosen. The owner switches a
   task to a candidate there, with no deploy (12.3). Pointing the task's own alias at the model in
   `infra/litellm/config.yaml` and redeploying the gateway does the same for good.

### 12.3 AI usage and the model settings

Every member sees their own model calls under **AI usage** (`/operations/ai`): each task's last
day and month, thirty days of history, each call with what it sent (built again from its source
and checked against the call) and what came back
([ADR 0048](../adr/0048-a-persons-model-calls-are-theirs-to-see-task-by-task.md),
[ADR 0049](../adr/0049-what-a-call-sent-is-rebuilt-and-proven-by-its-hash.md)). The owner also
sets each task's model, effort and pause, the daily limits, and judges again with a new model
([ADR 0050](../adr/0050-the-owner-sets-the-models-in-the-app-and-every-change-is-recorded.md)).
No variable: the limits of 12.1 become the defaults the owner's settings override.

1. The commit carries a migration that adds a column to the model calls (with a default) and
   four small shared tables. Take a manual backup before deploying it, as for any migration.
2. **Verify** the gateway's budget is read. `llm.check_budget` runs every 30 minutes on the
   worker and asks LiteLLM `GET /key/info` with the worker's own key. **AI usage** then shows
   "The gateway's budget" with its spend. If it says the budget could not be read, the reason
   is beside it: `http_401` or `http_403` means this LiteLLM version does not answer a key about
   itself, and the gauge stays empty (nothing else depends on it). The key is read for its spend,
   budget, reset and aliases and never stored; its owner is told once per budget period at 80%.
3. **Verify** a change takes effect without a deploy: on **AI usage → Reading a posting →
   Settings**, pause it, wait for the next `ranking.rank` (30 minutes), and see its calls listed
   as "Paused by the owner" and nothing judged; resume it. Every change is listed under
   "Changes to this task" and marked on the chart.
4. Choosing a candidate model asks first and shows its last evaluation (12.2), or that it was
   never evaluated. A model the worker's key may not call is marked as such: allow it first
   (12.2, step 2), or its calls fail and the work waits.
5. **Verify** a trial: open a call of **Judging a posting**, choose **Try it on another model**,
   pick `candidate-haiku` and an effort, and confirm. Within a minute its answer shows beside the
   call's, headed by its model and effort. It is a real call, paid for and counted in the day's
   limit. The same model at another effort is asked again; at the same effort, its stored answer
   is shown ([ADR 0053](../adr/0053-a-trial-names-its-effort-and-a-call-records-the-effort-it-asked-for.md)).
   The commit that added the effort carries a migration (a column with a default, and the
   unique index on stored answers widened by it): take a manual backup before deploying it.
6. **Verify** the dashboard ([ADR 0059](../adr/0059-the-ai-usage-page-has-a-dashboard-over-a-period.md)): **AI usage** opens on the last 30
   days, with six figures each compared with the 30 days before, cost and calls a day split
   between what runs on a schedule and what you asked for, calls by hour of the day, how calls
   ended, and "Where it went" grouped by task, kind of work, model or origin. Switch to 7 and
   90 days. The hours are your own time zone's (Settings); a burst in the morning hours is the
   schedule. No migration and no variable.

A call the gateway refuses is listed as "Gateway or network error", with the status and, when
the gateway names it, the cause as its reason: `http_400_credit_balance_too_low` (the Anthropic
account has no credit left), `http_400_budget_exceeded` (the worker's key spent its budget),
`http_429_rate_limit_error`. The message itself is not kept, since it can quote the request.
The first two fail every call until a person acts: the call says so, and each owner is told once
a day while it lasts, in the app and on the channels they linked. Seen on 2026-12-06,
before the cause was kept: a cover letter's call failed with a bare `http_400`, and a call made
by hand from the worker showed the credit was gone while the key had spent US$ 28 of US$ 60.
Postings left unjudged by an error stay in the queue; a CV or letter asked for meanwhile has to
be asked for again.

### 12.4 Looking an office up on the company's site

An office question in "Waiting for you" offers **Look it up on <site>** when the company has a
site on record, the map found nothing under its name (9.7), and no lookup has been made. The
worker then makes one model call with Anthropic's web search, held to that site, and keeps the
address only when the words of a page on it, as the search returns them, contain it
([ADR 0057](../adr/0057-an-office-is-looked-up-on-the-companys-site-in-one-call-checked-against-what-it-cites.md)).
The address fills the form with a link to its page; the person still adds the office. It is the
only call that carries a tool. No variable: it uses the extractor's alias, which the worker's
key already has, and is listed on **AI usage** as "Looking an office up on the web", with its
own model, effort and pause.

1. The commit carries a migration that adds one empty shared table. Take a manual backup before
   deploying it, as for any migration.
2. **Verify** the gateway passes the tool through: run `llm_spike` (7.3, step 6) and read its
   "web search with citations" line. A PASS with citations from `osmfoundation.org` means the
   lookup can work. A FAIL with `searches=0, results=0` means the tool was dropped: try LiteLLM's
   pass-through route as step 6 describes, on a test call first. An HTTP 400 can also mean web
   search is turned off for the organisation in the Claude Console.
3. **Verify** a lookup: on a question whose company has a site, press the button. Within a
   minute the card says what the site gives, with the page's words, or that nothing on it could
   be checked, with the pages it found. The call is listed on **AI usage**, its cost including
   one cent per search. A lookup that did not run says why and can be asked for again.

Each lookup is listed on the company's page in the admin under "lookups on the company's site".
Deleting one lets a person ask for it again.

### 12.5 Keeping calls for what a person asks

Each model task has two daily limits of its own, inside the account's: one for the calls the
schedule makes (reading and judging the feed, reading email, sector tags) and one for those a
person asks for (an application's analysis, a CV, a letter, a posting added by hand, an office
lookup, a CV import, a trial). Giving the scheduled tasks limits that add up to less than the
account's keeps the difference for the evening, when applications are prepared
([ADR 0058](../adr/0058-each-model-task-has-daily-limits-of-its-own-for-the-schedule-and-for-what-a-person-asks.md)).
No variable: only reading email has a default (40, as before); every other limit is empty until
the owner sets it.

1. The commit carries a migration: a column with a default on the model calls, an update that
   marks the calls a person asked for from the kind of entity they were for (run once per
   person, as row-level security requires), and the owner's email allowance, if it was changed,
   moved onto the email reader. Take a manual backup before deploying it, as for any migration.
2. **Verify** the existing calls were sorted: on **AI usage**, each task shows "On a schedule,
   24 h" and, for those a person can ask for, "When you ask, 24 h". After a day of use,
   **Writing CV lines and cover letters** counts only under "When you ask", and **Reading an
   email** only under "On a schedule", with the email limit the owner had (40 unless changed).
3. **Verify** the limits are set and kept: on **AI usage → Change the daily limits**, give
   **Reading a posting**, **Judging a posting** and **Suggesting sector tags** a limit on a
   schedule, so that with the email limit they add up to less than the account's limit. The
   line under the table says how many calls are kept for what you ask, and the tile "Calls kept
   for what you ask" says the same once saved. Each change is listed under the task's changes.
   Seen on 2026-12-08: limits on a schedule of 60, 40, 40 and 80 kept 30 of 250 calls for what
   a person asks, and the tile said so. A limit left empty showed "None" kept, naming the task.
4. **Verify** a scheduled task stops at its own limit and the evening's work still runs: once
   **Judging a posting** reaches its limit on a schedule, its next calls are listed as "Daily
   limit reached" with the reason `over_task_limit`, and the postings wait in line for the next
   day. Preparing an application, a tailored CV and a cover letter that evening still reach the
   model.

### 12.6 A tailored summary and skills line

A tailored CV's writer call also proposes the summary at the top and picks the skills line,
both checked in code and chosen by you like the lines
([ADR 0060](../adr/0060-a-tailored-cvs-summary-and-skills-line-are-proposed-with-its-lines.md)).
No variable and no key change: it is the same `writer` call. The CV's languages are also listed
one to a line.

1. The commit carries a migration: five columns on `cv_cvbuild`, each with a default of the
   database's own, and two checks that every existing CV meets. Take a manual backup before
   deploying it, as for any migration. CVs made before it keep their summary and their skills
   line as they were.
2. **Verify** on an application whose posting was read (10.3): **Tailored CV → Start a tailored
   CV**. With a summary of your own under **Settings → CV details**, the review page shows a
   **Summary** card under the header: your words, the proposal as a diff, the bullets it rests
   on, and the same three choices as a line. A proposal that claims more than its sources says
   why and its **Use the rewrite** is disabled. **Make the PDF** waits until the summary is
   chosen, and the bar says so.
3. **Verify** the **Skills** card below the lines lists at most twelve skills, the ones the
   posting looks for first, and **Also on your bullets** lists the rest. Removing and adding one
   is kept on reload, and a skill only on lines you left out is struck through and not printed.
4. **Verify** the PDF opens with the summary you chose, its skills line is the card's, and its
   languages are one to a line. Then `check_cv_build` (10.5) prints a `summary (…)` line and a
   `skills: …, each on a bullet shown` line, and ends with `OK`.
5. Without the gateway, step 2 shows no Summary card (your own summary is used) and the Skills
   card holds the skills code ranked: the posting's tools first.

### 12.7 An application form's questions

An application gets a page for its form's questions: pasted or typed in, sorted by code, answered
by code from your application facts or drafted by the writer from your bullets, then copied into
the employer's form ([ADRs 0061](../adr/0061-a-forms-questions-come-from-a-paste-or-from-the-person.md),
[0062](../adr/0062-facts-about-a-persons-circumstances-are-answered-in-code.md) and
[0063](../adr/0063-a-forms-other-answers-are-drafted-flagged-and-kept-only-when-saved.md)).
No variable and no key change: a paste is read by the `extractor`, the answers are drafted by the
`writer`, and both count in those tasks' limits for what you ask.

1. The commit carries a migration that only creates three tables (`cv_applicationform`,
   `cv_formquestion`, `cv_applicationfacts`) with row-level security; no existing row changes.
   Take a manual backup before deploying it, as for any migration.
2. **Verify** under **Settings → Application facts**: fill where you live, when you can start, a
   salary figure in CAD per year and a row for Canada; **Save**, reload, and they are kept. A
   currency that is not three letters is refused.
3. **Verify** on an application: **Application questions → Add the form's questions**. Paste the
   text of a real form (select everything on its page, copy) and press **Find the questions**.
   Within a minute the questions are listed in order, each with a topic; the salary in CAD and
   your city are already answered, marked **From your application facts**. A question the model
   gave that the paste does not hold is listed above, with **Add it anyway**, and not added.
4. **Verify** **Add a question by hand** adds one at the end; changing its topic answers it again;
   the arrows reorder; a self-identification question shows a note and no answer box.
5. **Verify** **Draft the answers**: within a minute or two the questions about your work and why
   this company have answers marked **Drafted from your bullets**, each with **Rests on N of your
   bullets**. One that claims more than its bullets names the sentence and why. Questions only you
   can answer (how you heard, a referral, other deadlines) stay empty with a note. On **AI usage**,
   the call is listed under **Answering an application form**, and its **What was sent** shows the
   questions and your bullets.
6. **Verify** editing an answer and **Save and check** checks it again; **Copy** puts it on the
   clipboard; **Keep in my answers** needs the box ticked while something is flagged, and the
   answer then appears under **Settings → Screening answers**. On another application, the same
   question added by hand is answered at once with **Your saved answer**, with no call.
7. **Verify** **Mark as entered** freezes the answer; **Draft the answers** again leaves it, and
   anything you wrote, as it was.
8. Without the gateway, step 3 says the model is not set up and keeps the paste; step 5 still
   fills the facts and leaves the rest empty, saying why.

### 12.8 Setting a posting aside

**Not for me** on a posting of the feed sets it aside, with a reason picked from a short list or
none; it moves to **Ruled out** at once and stays there until **Put back**. The thumbs are gone:
saving to the board is the positive answer, and the label sample offers what was saved or set
aside first ([ADR 0066](../adr/0066-a-posting-is-set-aside-with-a-reason-and-what-a-person-answered-is-labelled-first.md)).
No variable and no model call.

1. The commit carries a migration: two columns on the scores table, each with a default of the
   database's own, a check that every existing row meets, and an update that turns each thumb
   down on a posting still in play into a posting set aside with no reason (run once per person,
   as row-level security requires). The thumb columns stay in the table. Take a manual backup
   before deploying it, as for any migration.
2. **Verify** the thumbs given before: the postings that had a thumb down are under **Ruled out**,
   each saying "You set it aside." with **Put back**, and **Ranked** has that many fewer.
3. **Verify** on a posting in **Ranked**: **Not for me → Not the kind of work I do**. It leaves
   **Ranked** at once; under **Ruled out** it says "You set it aside: not the kind of work you
   do." After the next `ranking.rank` it is still there.
4. **Verify** **Put back** brings it back to **Ranked** with the score it had, without waiting for
   a run and without a model call (**AI usage** lists no new call for it).
5. **Verify** on **Label a sample**: a posting saved to the board or set aside for a reason other
   than the company is among the first offered as judged or not judged yet.

### 12.9 The kind of work

The judge also says whether a job is the kind of work the track is about, on the posting's own
words. A job of another kind keeps half its score, or the share set under **Settings →
Ranking**, and its seniority is not counted
([ADR 0067](../adr/0067-the-judge-says-whether-a-job-is-the-tracks-kind-of-work.md)). No
variable and no migration. The judging prompt becomes `fit-v2`; postings judged before keep
their verdicts and scores until judged again, which the owner asks for.

1. **Verify** after the first `ranking.rank` that judges something: **AI usage → Judging a
   posting** lists the new calls with the version `fit-v2`, and their **What was sent** includes
   the paragraph "Kind of work".
2. **Verify** a posting for another line of work judged since then: **Why it is here** shows the
   line "Another kind of work than your track" with "50% kept" and negative points, the seniority
   row says "not counted", and the posting's words follow the score.
3. **Verify** **AI usage → Judging a posting → Judge them again** counts the postings judged
   before, "from earlier instructions to the judge (N of them)", with the cost. Agreeing puts
   them back in line; each keeps its score until its turn, within the daily number. Optional:
   it spends a call per posting.

### 12.10 A limit on experience

A posting that states the most experience it accepts, below the years you give under
**Settings → Filters → Your years of experience**, is ruled out with the limit and your years
([ADR 0068](../adr/0068-a-stated-limit-on-experience-rules-a-posting-out.md)). No variable and
no migration. The reading prompt becomes `posting-v2`; postings read before keep their reading
and are not read again for this.

1. **Verify** under **Settings → Filters**: give your years of experience and **Save**; reload,
   and they are kept.
2. **Verify** after the next `ranking.rank` that reads new postings: **AI usage → Reading a
   posting** lists calls with the version `posting-v2`.
3. **Verify** when a posting that states such a limit has been read: it is under **Ruled out**,
   saying "It accepts no more than N years of experience, and you have M." Such postings are
   rare; until one comes, there is nothing more to see.
