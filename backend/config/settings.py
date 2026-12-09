"""Django settings.

Everything that differs between environments comes from environment variables, so one image
serves every service and no secret is ever written to a file in the repository.
"""

from __future__ import annotations

import os
from datetime import time, timedelta
from pathlib import Path
from typing import Any

import dj_database_url
from celery.schedules import crontab
from django.core.exceptions import ImproperlyConfigured
from django.utils.csp import CSP

BASE_DIR = Path(__file__).resolve().parent.parent


def env(name: str, default: str | None = None) -> str:
    """Read a setting from NAME, or from the file named by NAME_FILE.

    The file form is for secrets mounted into one container only (the migrate service's
    database credentials), which must not appear in an environment shared between services.
    """
    file_path = os.environ.get(f"{name}_FILE")
    if file_path:
        return Path(file_path).read_text(encoding="utf-8").strip()
    value = os.environ.get(name, default)
    if value is None:
        raise ImproperlyConfigured(f"Environment variable {name} is required.")
    return value


def env_bool(name: str, default: bool = False) -> bool:
    return os.environ.get(name, "1" if default else "0").strip().lower() in {"1", "true", "yes"}


def env_list(name: str) -> list[str]:
    return [item.strip() for item in os.environ.get(name, "").split(",") if item.strip()]


DEBUG = env_bool("DJANGO_DEBUG")

# Which of the image's services this process is. The api must never run with the schema owner's
# credentials; apps.tenancy.checks uses this to tell the two apart.
SERVICE_NAME = env("SERVICE_NAME", "api")

SECRET_KEY = env("DJANGO_SECRET_KEY")

# The public hostname comes from the environment. The loopback names are always accepted because
# the container health check calls the app directly; the reverse proxy only forwards requests
# for the public hostname, so they are not reachable from outside.
ALLOWED_HOSTS = [*env_list("DJANGO_ALLOWED_HOSTS"), "localhost", "127.0.0.1", "[::1]"]
# Hosts, with their port, on which the admin is served instead of the app: for example
# "localhost:8001" for an SSH tunnel to the api container. Empty, the default, serves it
# nowhere. Never the public hostname: see config.admin_host.
ADMIN_HOSTS = [host.lower() for host in env_list("DJANGO_ADMIN_HOSTS")]
CSRF_TRUSTED_ORIGINS = env_list("DJANGO_CSRF_TRUSTED_ORIGINS")

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.staticfiles",
    # The owner's admin for the shared catalog (config.admin). Served on internal hosts only.
    "django.contrib.admin",
    "django.contrib.messages",
    "ninja",
    "apps.tenancy",
    "apps.accounts",
    "apps.profiles",
    "apps.experience",
    "apps.cv",
    "apps.ranking",
    "apps.applications",
    "apps.companies",
    "apps.geo",
    "apps.sources",
    "apps.postings",
    "apps.documents",
    "apps.llm",
    "apps.notifications",
    "apps.mail",
    "apps.demo",
    "apps.operations",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    # Before anything resolves a URL: an internal host gets the admin's URLconf.
    "config.admin_host.AdminHostMiddleware",
    "config.static.SpaWhiteNoiseMiddleware",
    "django.middleware.csp.ContentSecurityPolicyMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    # Only the admin uses it, to say what an action did.
    "django.contrib.messages.middleware.MessageMiddleware",
    # Order matters: the tenant context needs request.user, and the demo guard must run inside
    # the same request cycle so its 403 never touches tenant data.
    "apps.tenancy.middleware.TenantContextMiddleware",
    "apps.accounts.demo.DemoGuardMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
# The catch-all route serves the single-page app, so there is never a slash to append.
APPEND_SLASH = False

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                # The admin's templates need both.
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ]
        },
    }
]

# --- Database
# One DSN per process. The api and the workers get the `app` role; only the migrate service gets
# `migrator`. Row-level security is the reason: see docs/planning, section 3.3.
DATABASES = {
    "default": dj_database_url.parse(
        env("DATABASE_URL"),
        conn_max_age=60,
        conn_health_checks=True,
    )
}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --- Authentication
AUTH_USER_MODEL = "accounts.User"
AUTHENTICATION_BACKENDS = ["django.contrib.auth.backends.ModelBackend"]
# Argon2 only: there are no legacy hashes to keep verifying.
PASSWORD_HASHERS = ["django.contrib.auth.hashers.Argon2PasswordHasher"]
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 12},
    },
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# Failed sign-ins allowed per window before the answer becomes 429. The pair limit stops guessing
# against one account from one place; the wider limits stop spreading the guesses out.
LOGIN_FAILURE_WINDOW_SECONDS = 15 * 60
LOGIN_MAX_FAILURES_PER_EMAIL_AND_IP = 5
LOGIN_MAX_FAILURES_PER_EMAIL = 20
LOGIN_MAX_FAILURES_PER_IP = 30

# How many reverse proxies sit in front of the app and append to X-Forwarded-For. Zero means the
# header is ignored, because without a proxy the client writes it.
TRUSTED_PROXY_COUNT = int(env("TRUSTED_PROXY_COUNT", "0"))

# --- Sessions and CSRF
# The session table stores a hash of the key, so a database leak does not hand out live sessions.
SESSION_ENGINE = "apps.accounts.session_backend"
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SECURE = not DEBUG
# Readable by the single-page app on purpose: it echoes the value in the X-CSRFToken header.
CSRF_COOKIE_HTTPONLY = False

# --- Transport and browser hardening
if TRUSTED_PROXY_COUNT > 0:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_HSTS_SECONDS = int(env("DJANGO_HSTS_SECONDS", "0"))
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"
# HTTP is redirected to HTTPS by the reverse proxy; doing it here too would redirect the
# container health check, which arrives over plain HTTP from inside the network.
SILENCED_SYSTEM_CHECKS = ["security.W008"]

# Posting and email text is untrusted (project rule 6). The app renders it as text, and this
# header makes sure that a mistake there still cannot run a script.
SECURE_CSP = {
    "default-src": [CSP.SELF],
    "script-src": [CSP.SELF],
    # Component libraries position popovers with inline style attributes.
    "style-src": [CSP.SELF, CSP.UNSAFE_INLINE],
    "img-src": [CSP.SELF, "data:"],
    "object-src": [CSP.NONE],
    "base-uri": [CSP.SELF],
    "form-action": [CSP.SELF],
    "frame-ancestors": [CSP.NONE],
}

# --- Background work (Celery)
# The broker only carries the queue; nothing that must survive a restart is kept in it.
# The default is the local development container (infra/docker-compose.dev.yml).
CELERY_BROKER_URL = env("REDIS_URL", "redis://127.0.0.1:6380/0")
CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP = True
# Named because the production worker listens on a queue by name (infra/entrypoint.sh). Left
# unset, Celery sends to a queue called "celery", which that worker never reads.
CELERY_TASK_DEFAULT_QUEUE = "default"
# Results are written to the database by the tasks themselves.
CELERY_TASK_IGNORE_RESULT = True
# Acknowledged after the task finishes, so one interrupted by a restart runs again. Every task
# is written to be safe to repeat.
CELERY_TASK_ACKS_LATE = True
CELERY_TASK_REJECT_ON_WORKER_LOST = True
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_TASK_SOFT_TIME_LIMIT = 4 * 60
CELERY_TASK_TIME_LIMIT = 5 * 60
CELERY_TIMEZONE = "UTC"
CELERY_TASK_ALWAYS_EAGER = env_bool("CELERY_TASK_ALWAYS_EAGER")
CELERY_TASK_EAGER_PROPAGATES = CELERY_TASK_ALWAYS_EAGER
# Tasks that open a mailbox (named mailbox.*) go to their own queue, which only the mail reader
# reads: it is the one service that holds the key a stored mailbox password opens with (ADR
# 0038).
CELERY_TASK_ROUTES = {"mailbox.*": {"queue": "mail"}}
# What beat runs, and how often. `interval` is also how /api/operations decides that a task is
# overdue, so it is kept next to the schedule it describes.
SCHEDULED_TASKS: dict[str, dict[str, Any]] = {
    # Once a day, at a time of day (UTC; a quarter past four in the morning in Toronto in
    # winter). An interval is counted from the last run the scheduler remembers, and a
    # scheduler that cannot keep its schedule on the server forgets it at every deploy
    # (infra/entrypoint.sh): counted that way, a daily task runs only if a whole day passes
    # without one (ADRs 0027, 0064).
    "operations.housekeeping": {"interval": timedelta(hours=24), "at": time(9, 15)},
    "postings.sweep_stalled_captures": {"interval": timedelta(minutes=10)},
    "experience.sweep_stalled_imports": {"interval": timedelta(minutes=10)},
    # Asks which boards are due; a board's own interval is kept on its company, in the
    # database, because the scheduler can lose its timers at a deploy.
    "sources.poll_boards": {"interval": timedelta(minutes=15)},
    # The same for saved searches: each is due once a day, and this only asks which are.
    "sources.run_saved_searches": {"interval": timedelta(minutes=30)},
    # Looks for the boards of a few employers the searches named, and follows what it finds
    # for the people whose searches named them (apps.sources.discovery).
    "sources.discover_companies": {"interval": timedelta(hours=1)},
    # Places offices that have an address and no coordinates, a few at a time.
    "geo.locate_offices": {"interval": timedelta(minutes=30)},
    # Cheap: it filters, and embeds only what is new. Judging has its own daily allowance.
    "ranking.rank": {"interval": timedelta(minutes=30)},
    # Only asks whose untagged companies are due: a call waits for twenty of them or for the
    # first to have waited twelve hours, so most runs make no call (apps.profiles.tagging).
    "profiles.suggest_tags": {"interval": timedelta(hours=1)},
    # Asks the gateway what the worker's key has spent of its budget (apps.llm.budget).
    "llm.check_budget": {"interval": timedelta(minutes=30)},
    # Linking a chat waits for this; a minute is the longest a person should have to wait.
    "notifications.poll_telegram": {"interval": timedelta(minutes=1)},
    "notifications.deliver": {"interval": timedelta(minutes=5)},
    # Reminders are about dates; a quarter of an hour after one comes due is soon enough.
    "notifications.scan_reminders": {"interval": timedelta(minutes=15)},
    # Asks whose digest is due. The hour is the person's own and "once today" is a row in the
    # database, so a deploy at the wrong minute delays a digest and never drops or repeats it.
    "notifications.send_digests": {"interval": timedelta(minutes=15)},
    # Runs in the mail reader (the `mail` queue): mail from the senders on each person's list.
    # A mailbox that failed waits as long as its error says (apps.mail.accounts).
    "mailbox.poll": {"interval": timedelta(minutes=15)},
    # On the worker: messages the model has not read yet (no gateway, the day's allowance used,
    # a failed call). New ones are read as soon as they are fetched, without waiting for this.
    "mail.read_waiting": {"interval": timedelta(minutes=30)},
}


def _beat_schedule(spec: dict[str, Any]) -> Any:
    """A time of day where the task names one, its interval otherwise."""
    at = spec.get("at")
    return crontab(hour=at.hour, minute=at.minute) if at is not None else spec["interval"]


CELERY_BEAT_SCHEDULE = {
    name: {"task": name, "schedule": _beat_schedule(spec)} for name, spec in SCHEDULED_TASKS.items()
}

# --- Model gateway (apps.llm)
# LiteLLM's Anthropic-format endpoint, which only the worker can reach. Empty means there is no
# gateway: model tasks are recorded as not evaluated and nothing else changes (rule 8). The key
# is read when a call is made, from LLM_GATEWAY_KEY or the file LLM_GATEWAY_KEY_FILE names.
LLM_GATEWAY_URL = env("LLM_GATEWAY_URL", "")
# The model each task asks the gateway for (an alias in infra/litellm/config.yaml), its effort
# and its output limit. Thinking is adaptive everywhere and counts toward max_tokens. A task may
# also have a default daily limit of its own, for the calls the schedule makes
# (`automatic_per_day`) and for those a person asks for (`asked_per_day`); without one, only
# LLM_DAILY_CALLS_PER_USER holds it. The owner sets them in the app (ADR 0058).
LLM_TASKS: dict[str, dict[str, Any]] = {
    "extractor": {"model": env("LLM_MODEL_EXTRACTOR", "extractor"), "effort": "low"},
    "fit-judge": {"model": env("LLM_MODEL_FIT_JUDGE", "fit-judge"), "effort": "medium"},
    # Reads at most 40 emails per person in any 24 hours, inside LLM_DAILY_CALLS_PER_USER: the
    # rest of the day's calls stay for the feed and the other tasks. A full look back takes a
    # few days.
    "email-classifier": {
        "model": env("LLM_MODEL_EMAIL_CLASSIFIER", "email-classifier"),
        "effort": "low",
        "automatic_per_day": 40,
    },
    "writer": {"model": env("LLM_MODEL_WRITER", "writer"), "effort": "high"},
    # Reading a CV into the experience bank. The same alias as the extractor, so the worker's
    # key needs no change; its own entry because the answer copies most of the document back,
    # which takes more tokens and more time than reading a posting does.
    "bank-import": {
        "model": env("LLM_MODEL_EXTRACTOR", "extractor"),
        "effort": "medium",
        "max_tokens": 32000,
        "timeout": 300.0,
    },
    # Suggesting sector tags for up to twenty companies a call. The extractor's alias: it reads
    # short texts and quotes them, as the extractor does, and the worker's key already has it.
    "company-tagger": {
        "model": env("LLM_MODEL_EXTRACTOR", "extractor"),
        "effort": "low",
        "max_tokens": 8000,
    },
    # Looking an office up on a company's own site, with web search, when a person asks
    # (ADR 0057). The extractor's alias, which the worker's key already has; the answer is one
    # line, and the searches' results count as input, not output.
    "office-finder": {
        "model": env("LLM_MODEL_EXTRACTOR", "extractor"),
        "effort": "low",
        "max_tokens": 8000,
    },
}
for _task in LLM_TASKS.values():
    _task.setdefault("max_tokens", 16000)
# The gateway's aliases and the model behind each, as infra/litellm/config.yaml has them (a test
# keeps the two the same). Shown beside each task, and the only models a task can be set to in
# the app: the app asks for an alias, never for a model.
LLM_GATEWAY_ALIASES: dict[str, str] = {
    "extractor": "claude-opus-5-5",
    "fit-judge": "claude-opus-5-5",
    "email-classifier": "claude-opus-5-5",
    "writer": "claude-opus-5-5",
    "candidate-sonnet": "claude-sonnet-5-5",
    "candidate-haiku": "claude-haiku-5-5",
    "embedder": "text-embedding-3-large",
}
LLM_EFFORTS = ("low", "medium", "high", "xhigh", "max")
LLM_TIMEOUT_SECONDS = float(env("LLM_TIMEOUT_SECONDS", "120"))
# Calls that reached the model, per user, in any 24 hours, every task together. A backstop under
# the gateway's own budget; each task's own limits and the daily cap of judged postings sit
# inside it. Embedding batches have their own allowance of texts and are not counted here.
LLM_DAILY_CALLS_PER_USER = int(env("LLM_DAILY_CALLS_PER_USER", "100"))
# Server-side refusal fallbacks. Off until the gateway spike shows LiteLLM forwards them.
LLM_REFUSAL_FALLBACKS = env_bool("LLM_REFUSAL_FALLBACKS")
# How a call is priced when the gateway reports an alias instead of a model id.
LLM_PRICED_AS = env("LLM_PRICED_AS", "claude-opus-5-5")

# --- Embeddings (apps.llm.embeddings)
# Through the same gateway, with the OpenAI SDK, under the alias `embedder`. Off until the
# alias has a provider key behind it and the worker's key may call it: until then the ranking
# stops before comparing postings with tracks, and says so.
EMBEDDINGS_ENABLED = env_bool("EMBEDDINGS_ENABLED")
EMBEDDING_ALIAS = env("LLM_MODEL_EMBEDDER", "embedder")
# Asked of the model explicitly, so that the size of a stored vector is this app's decision.
# 1536 keeps an index possible later: pgvector's stop at 2,000.
EMBEDDING_DIMENSIONS = int(env("EMBEDDING_DIMENSIONS", "1536"))
EMBEDDING_PRICED_AS = env("EMBEDDING_PRICED_AS", "text-embedding-3-large")
# Texts sent in one request, and texts embedded for one person in any 24 hours.
EMBEDDING_BATCH_SIZE = 64
EMBEDDINGS_DAILY_TEXTS_PER_USER = int(env("EMBEDDINGS_DAILY_TEXTS_PER_USER", "5000"))

# --- Notifications
# The bot's public username, which the api needs to build a link. Only the worker uses its
# token: TELEGRAM_BOT_TOKEN, or the file TELEGRAM_BOT_TOKEN_FILE names (apps.notifications).
TELEGRAM_BOT_USERNAME = env("TELEGRAM_BOT_USERNAME", "")
# The public address of the app, for links in pushed messages. Empty sends no link.
APP_BASE_URL = env("APP_BASE_URL", "")

# Email as a channel, through the SMTP server the instance is given. Off until SMTP_HOST is set.
# Only the worker sends, and only it is given the password (SMTP_PASSWORD, or the file
# SMTP_PASSWORD_FILE names).
SMTP_HOST = env("SMTP_HOST", "")
SMTP_PORT = int(env("SMTP_PORT", "587"))
SMTP_USER = env("SMTP_USER", "")
# STARTTLS on the submission port is what nearly every provider offers. Port 465 wants TLS from
# the first byte instead (SMTP_SSL=1); the two exclude each other.
SMTP_SSL = env_bool("SMTP_SSL")
MAILERS = {
    "default": {
        "BACKEND": "django.core.mail.backends.smtp.EmailBackend",
        "OPTIONS": {
            "host": SMTP_HOST or "localhost",
            "port": SMTP_PORT,
            "username": SMTP_USER,
            "password": env("SMTP_PASSWORD", ""),
            "use_tls": not SMTP_SSL,
            "use_ssl": SMTP_SSL,
            # A send that hangs must not hold the worker: it is retried on the next run.
            "timeout": 20,
        },
    }
}
DEFAULT_FROM_EMAIL = env("EMAIL_FROM", "") or SMTP_USER or "job-seeker@localhost"

# Web push. The public key is what browsers subscribe with, so the api needs it; the private
# key signs each push, and only the worker has it (VAPID_PRIVATE_KEY, or the file
# VAPID_PRIVATE_KEY_FILE names). `manage.py vapid_key` makes a pair. Off until both are set.
VAPID_PUBLIC_KEY = env("VAPID_PUBLIC_KEY", "").strip()
# Who a push service may write to about this server: "mailto:" and an address, or an https
# address. Push services require one.
VAPID_SUBJECT = env("VAPID_SUBJECT", "").strip()
# The push services a subscription may name. A browser supplies the address a push is sent
# to; anything outside these is refused (project rule 6).
WEBPUSH_SERVICES = [
    "fcm.googleapis.com",
    "updates.push.services.mozilla.com",
    "push.apple.com",
    "notify.windows.com",
]

# Every outbound request names the app (project rule 7). Add a contact address at deploy time.
# Empty counts as unset: the compose file passes the variable through even when nobody set it,
# and an empty User-Agent would name nobody.
HTTP_USER_AGENT = (
    env("HTTP_USER_AGENT", "").strip() or "job-seeker/0.1 (self-hosted job-search assistant)"
)

# --- Sources (apps.sources)
# Adzuna, the aggregator behind saved searches. The id is not a secret and tells the api that
# the source is set up; the key is read by the worker when a search is made, from ADZUNA_APP_KEY
# or the file ADZUNA_APP_KEY_FILE names. Without both, no search is run and nothing fails.
ADZUNA_APP_ID = env("ADZUNA_APP_ID", "")
ADZUNA_COUNTRY = env("ADZUNA_COUNTRY", "ca")
# A ceiling of our own under the plan's, whatever that is: the account page shows the real one.
ADZUNA_MAX_REQUESTS_PER_DAY = int(env("ADZUNA_MAX_REQUESTS_PER_DAY", "60"))

# --- Ranking (apps.ranking)
# What a bare "$" in a posting's text means here. A sign with no country on it is the local
# dollar; a posting that names another currency says so and is read as that.
DEFAULT_CURRENCY = env("DEFAULT_CURRENCY", "CAD")

# --- Map data (apps.geo)
# Which geocoder places an office's address: "nominatim", or empty for none, in which case
# offices are placed by hand in the admin. Only offices are ever sent to it, never a home.
GEOCODER = env("GEOCODER", "").strip().lower()
# Limits what the geocoder searches, so that a street name is not found on another continent.
GEOCODER_COUNTRY_CODES = env("GEOCODER_COUNTRY_CODES", "ca")

# --- The demo tenant and the guest login
# The synthetic persona the guest sees, rebuilt by `manage.py seed_demo` (demo/ in the repository).
DEMO_DIR = Path(env("DEMO_DIR", str(BASE_DIR.parent / "demo")))
DEMO_EMAIL = env("DEMO_EMAIL", "guest@demo.invalid")
# Off by default: the plan allows the guest in only once the isolation suite and the meta-test
# pass on the deployed instance.
DEMO_LOGIN_ENABLED = env_bool("DEMO_LOGIN_ENABLED")
DEMO_SESSION_SECONDS = 2 * 60 * 60
DEMO_LOGINS_PER_ADDRESS = 10

# --- Email reading (apps.mail)
# The public half of the key pair that seals each mailbox password. The api seals with it;
# only the mail reader holds the private half, as a file mounted into it alone
# (MAIL_SEAL_PRIVATE_KEY_FILE, read when a password is opened). Empty: no mailbox can be
# connected, and nothing else changes.
MAIL_SEAL_PUBLIC_KEY = env("MAIL_SEAL_PUBLIC_KEY", "").strip()
# --- Documents
# Where uploaded documents' bytes are kept (apps.documents.store), and the largest accepted.
DOCUMENT_STORE = "apps.documents.store.DatabaseStore"
DOCUMENT_MAX_BYTES = 10 * 1024 * 1024

# --- Static files and the single-page app
STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}

# The built web client. WhiteNoise serves its files from the site root; any other path falls
# through to the catch-all view, which returns index.html.
WEB_DIST_DIR = Path(env("WEB_DIST_DIR", str(BASE_DIR.parent / "web" / "dist")))
WHITENOISE_ROOT = WEB_DIST_DIR if WEB_DIST_DIR.is_dir() else None

# --- Locale
LANGUAGE_CODE = "en-ca"
TIME_ZONE = "UTC"
USE_I18N = False
USE_TZ = True

# --- Logging
# Console only: the platform collects stdout. Request bodies and user data are never logged.
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "plain": {"format": "%(asctime)s %(levelname)s %(name)s %(message)s"},
    },
    "handlers": {
        "console": {"class": "logging.StreamHandler", "formatter": "plain"},
    },
    "root": {"handlers": ["console"], "level": env("LOG_LEVEL", "INFO")},
    # Libraries have log lines of their own, and two of them write what must never be logged.
    # The HTTP library logs every request's full address at INFO, and some addresses carry a
    # secret: the Telegram bot's token is in its path, and an aggregator takes its key in the
    # query string. The model SDKs log whole request bodies at DEBUG, which is posting and CV
    # text. Pinned here, by name, so that LOG_LEVEL=DEBUG cannot turn either on; their warnings
    # and errors still show. Both HTTP names are listed because the SDKs moved from one library
    # to its successor.
    "loggers": {
        "httpx2": {"level": "WARNING"},
        "httpx": {"level": "WARNING"},
        "anthropic": {"level": "WARNING"},
        "openai": {"level": "WARNING"},
        # The PDF renderer logs each step of every layout at INFO, and a warning can quote the
        # CV's own text (a character it could not draw, a style it skipped). Errors still show.
        "weasyprint": {"level": "ERROR"},
    },
}
