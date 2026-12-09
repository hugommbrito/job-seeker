#!/bin/sh
# One image, one command per service. The first argument names the service.
set -e

case "${1:-api}" in
  api)
    export SERVICE_NAME=api
    # Refuses to start if the database role could bypass row-level security (a superuser, a
    # role with BYPASSRLS, or the schema owner). Failing here is better than serving every
    # tenant's rows to everyone.
    python manage.py check --deploy --database default
    exec gunicorn config.wsgi:application \
      --bind "0.0.0.0:${PORT:-8000}" \
      --workers "${WEB_CONCURRENCY:-2}" \
      --access-logfile -
    ;;
  worker)
    export SERVICE_NAME=worker
    # The same refusal as the api: the worker writes tenant data, so it must be bound by
    # row-level security.
    python manage.py check --database default
    exec celery -A config worker --loglevel=INFO \
      --concurrency "${WORKER_CONCURRENCY:-2}" --queues default
    ;;
  mail-reader)
    # Reads mailboxes, read-only. The one service the key that opens a stored mailbox password
    # is mounted into (ADR 0038), so it alone takes the `mail` queue, one task at a time.
    export SERVICE_NAME=mail-reader
    python manage.py check --database default
    exec celery -A config worker --loglevel=INFO --concurrency 1 --queues mail
    ;;
  beat)
    # Only schedules: it enqueues and reads no tenant data. Run exactly one.
    export SERVICE_NAME=beat
    # When each task last ran, kept in a directory of the server mounted here. Kept in /tmp, it
    # was forgotten at every deploy, which put every interval back to its start, and deploys
    # closer together than an interval held that task off altogether (ADR 0064). A directory
    # this user cannot write to (the server step was skipped) must not stop the schedule: the
    # old place is used and the log says so.
    schedule_dir=/var/lib/beat
    if [ ! -w "$schedule_dir" ] || [ ! -x "$schedule_dir" ]; then
      echo "beat: cannot write to $schedule_dir, so the schedule is kept in /tmp and forgotten at every deploy (docs/operations/deploy.md, 7.5)" >&2
      schedule_dir=/tmp
    fi
    exec celery -A config beat --loglevel=INFO --schedule "$schedule_dir/celerybeat-schedule"
    ;;
  migrate)
    # The only service that connects as the schema owner.
    export SERVICE_NAME=migrate
    python manage.py migrate --noinput
    # The guest's synthetic tenant is rebuilt on every deploy, from demo/ in the image.
    if [ "${DEMO_SEED:-0}" = "1" ]; then
      python manage.py seed_demo
    fi
    ;;
  manage)
    shift
    exec python manage.py "$@"
    ;;
  *)
    exec "$@"
    ;;
esac
