"""Background work: the Celery set-up, the run records and `/api/operations`."""

from __future__ import annotations

import re
from datetime import timedelta
from pathlib import Path

import pytest
from celery.beat import PersistentScheduler, ScheduleEntry
from celery.schedules import crontab
from django.conf import settings
from django.utils import timezone

from apps.accounts.models import LoginThrottle, Role
from apps.operations.models import RunOutcome, TaskRun
from apps.operations.runs import recorded
from apps.operations.tasks import housekeeping
from config.celery import app

pytestmark = pytest.mark.django_db


def test_every_scheduled_task_exists_and_is_in_the_beat_schedule():
    app.loader.import_default_modules()
    for name in settings.SCHEDULED_TASKS:
        assert name in app.tasks, f"{name} is scheduled but no task has that name"
        assert settings.CELERY_BEAT_SCHEDULE[name]["task"] == name


def test_a_task_that_runs_once_a_day_runs_at_a_time_of_day():
    # An interval is counted from the last run the scheduler remembers, and a scheduler that
    # cannot keep its schedule forgets it at every deploy. A daily task scheduled that way runs
    # only if a whole day passes without one.
    for name, spec in settings.SCHEDULED_TASKS.items():
        schedule = settings.CELERY_BEAT_SCHEDULE[name]["schedule"]
        if spec["interval"] >= timedelta(hours=6):
            assert "at" in spec, f"{name}: a long interval needs a time of day"
            assert isinstance(schedule, crontab)
            assert (schedule.hour, schedule.minute) == ({spec["at"].hour}, {spec["at"].minute})
        else:
            assert schedule == spec["interval"]
    assert "at" in settings.SCHEDULED_TASKS["operations.housekeeping"]


def test_a_scheduler_that_reopens_its_file_carries_each_task_on_from_its_last_run(tmp_path):
    # Why beat's schedule is kept on the server (ADR 0064). Started on a new file, as it was in
    # /tmp after every deploy, the scheduler waits a whole interval before running anything,
    # whenever the task last ran; deploys closer together than an interval kept such a task
    # from running at all.
    name = "ranking.rank"
    interval = settings.SCHEDULED_TASKS[name]["interval"]

    def start(filename: str) -> PersistentScheduler:
        return PersistentScheduler(app=app, schedule_filename=str(tmp_path / filename))

    scheduler = start("kept")
    last_run = timezone.now() - 2 * interval
    scheduler.schedule[name] = ScheduleEntry(
        name=name, task=name, schedule=interval, last_run_at=last_run, app=app
    )
    # What beat does when a deploy stops it.
    scheduler.close()

    reopened = start("kept")
    assert reopened.schedule[name].last_run_at == last_run
    assert reopened.schedule[name].is_due().is_due
    reopened.close()

    fresh = start("new")
    due, next_check = fresh.schedule[name].is_due()
    fresh.close()
    assert not due
    assert next_check == pytest.approx(interval.total_seconds(), abs=60)


def test_the_production_worker_reads_the_queue_tasks_are_sent_to():
    # Tests run tasks in-process and `make worker` reads the default queue, whatever its name,
    # so only this comparison notices when the two sides of the broker disagree.
    entrypoint = (Path(__file__).resolve().parents[2] / "infra" / "entrypoint.sh").read_text()
    # Which service reads which queue: the worker the default one, the mail reader its own.
    readers = dict(
        re.findall(r"\n  ([a-z-]+)\)\n(?:(?!;;).)*?--queues (\S+)", entrypoint, flags=re.S)
    )
    assert readers == {"worker": "default", "mail-reader": "mail"}
    assert app.conf.task_default_queue == readers["worker"]
    app.loader.import_default_modules()
    for name in settings.SCHEDULED_TASKS:
        queue = app.amqp.router.route({}, name)["queue"].name
        expected = readers["mail-reader"] if name.startswith("mailbox.") else readers["worker"]
        assert queue == expected, name


def test_tasks_survive_a_restart_instead_of_being_lost():
    assert app.conf.task_acks_late is True
    assert app.conf.task_reject_on_worker_lost is True
    assert app.conf.worker_prefetch_multiplier == 1
    assert app.conf.task_time_limit > app.conf.task_soft_time_limit


def test_a_run_records_its_counts():
    with recorded("example") as counts:
        counts["things"] = 3
    run = TaskRun.objects.get()
    assert run.outcome == RunOutcome.OK
    assert run.counts == {"things": 3}
    assert run.finished_at >= run.started_at


def test_a_failed_run_records_the_error_class_and_not_its_message():
    def fail() -> None:
        with recorded("example") as counts:
            counts["before"] = 1
            raise ValueError("private detail")

    with pytest.raises(ValueError, match="private detail"):
        fail()
    run = TaskRun.objects.get()
    assert run.outcome == RunOutcome.ERROR
    assert run.error == "ValueError"
    assert run.counts == {"before": 1}


def test_housekeeping_clears_what_has_expired():
    now = timezone.now()
    LoginThrottle.objects.create(key="old", failures=1, window_start=now - timedelta(days=1))
    TaskRun.objects.create(name="ancient", started_at=now - timedelta(days=60), outcome="ok")
    housekeeping.delay()
    assert not LoginThrottle.objects.filter(key="old").exists()
    assert not TaskRun.objects.filter(name="ancient").exists()
    run = TaskRun.objects.get(name="operations.housekeeping")
    assert run.outcome == RunOutcome.OK
    assert run.counts == {"throttle_windows": 1, "task_runs": 1, "source_runs": 0}


def test_operations_is_for_the_owner(make_user, client_for):
    assert client_for(make_user(role=Role.MEMBER)).get("/api/operations").status_code == 403
    assert client_for(make_user(role=Role.DEMO)).get("/api/operations").status_code == 403
    response = client_for(make_user(role=Role.OWNER)).get("/api/operations")
    assert response.status_code == 200
    names = [task["name"] for task in response.json()["tasks"]]
    assert names == sorted(settings.SCHEDULED_TASKS)


def _status(client, name):
    tasks = client.get("/api/operations").json()["tasks"]
    return next(task for task in tasks if task["name"] == name)


def test_a_task_that_never_succeeded_or_stopped_succeeding_is_overdue(make_user, client_for):
    owner = client_for(make_user(role=Role.OWNER))
    name = "operations.housekeeping"
    assert _status(owner, name)["overdue"] is True

    now = timezone.now()
    TaskRun.objects.create(name=name, started_at=now, finished_at=now, outcome=RunOutcome.OK)
    status = _status(owner, name)
    assert status["overdue"] is False
    assert status["runs_last_day"] == 1

    TaskRun.objects.all().delete()
    long_ago = now - timedelta(days=3)
    TaskRun.objects.create(name=name, started_at=long_ago, finished_at=long_ago, outcome="ok")
    TaskRun.objects.create(name=name, started_at=now, finished_at=now, outcome=RunOutcome.ERROR)
    status = _status(owner, name)
    assert status["overdue"] is True
    assert status["last_outcome"] == "error"
    assert status["failures_last_day"] == 1
