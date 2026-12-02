"""`/api/operations`: whether the background work is getting done. For the owner only.

`/health` answers "is the process up" and touches nothing. This answers the questions that
matter once there is background work: did each scheduled task run, recently, and succeed; and
is every source of postings being read, or has one asked to be left alone.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from django.conf import settings
from django.http import HttpRequest
from django.utils import timezone
from ninja import Router, Schema
from ninja.errors import HttpError

from apps.accounts.demo import demo_denied
from apps.accounts.models import Role, User
from apps.llm.registry import tasks_of
from apps.operations.models import RunOutcome, TaskRun
from apps.sources.models import RunOutcome as ReadingOutcome
from apps.sources.models import Source, SourceRun, SourceState

router = Router(tags=["operations"])

# A scheduled task is overdue once its last success is older than this many intervals.
OVERDUE_AFTER_INTERVALS = 2


class TaskStatus(Schema):
    name: str
    interval_seconds: int
    last_started_at: datetime | None
    last_outcome: RunOutcome | None
    last_error: str
    last_counts: dict[str, int]
    last_success_at: datetime | None
    runs_last_day: int
    failures_last_day: int
    overdue: bool
    # The model tasks it makes calls for (apps.llm.registry); empty when it calls no model.
    model_tasks: list[str]


class SourceStatus(Schema):
    source: Source
    paused: bool
    # Machine-readable: "http_429", "http_403" or "failures". Empty when not paused.
    pause_reason: str
    paused_until: datetime | None
    consecutive_failures: int
    last_run_at: datetime | None
    last_outcome: ReadingOutcome | None
    last_error: str
    # Readings in the last day, and how many of them did not end well.
    runs_last_day: int
    failures_last_day: int
    last_success_at: datetime | None


class OperationsOut(Schema):
    now: datetime
    tasks: list[TaskStatus]
    sources: list[SourceStatus]


def require_owner(request: HttpRequest) -> None:
    user = request.user
    if not isinstance(user, User) or user.role != Role.OWNER:
        raise HttpError(403, "Only the owner can see this.")


def task_status(name: str, interval: timedelta, now: datetime) -> TaskStatus:
    runs = TaskRun.objects.filter(name=name)
    last = runs.order_by("-started_at").first()
    last_success = (
        runs.filter(outcome=RunOutcome.OK)
        .order_by("-finished_at")
        .values_list("finished_at", flat=True)
    ).first()
    recent = runs.filter(started_at__gte=now - timedelta(days=1))
    return TaskStatus(
        name=name,
        interval_seconds=int(interval.total_seconds()),
        last_started_at=last.started_at if last else None,
        last_outcome=RunOutcome(last.outcome) if last else None,
        last_error=last.error if last else "",
        last_counts=last.counts if last else {},
        last_success_at=last_success,
        runs_last_day=recent.count(),
        failures_last_day=recent.filter(outcome=RunOutcome.ERROR).count(),
        # Never having succeeded counts as overdue: right after a first deploy that is expected
        # for a moment; any later, beat or the worker is not running.
        overdue=last_success is None or now - last_success > interval * OVERDUE_AFTER_INTERVALS,
        model_tasks=tasks_of(name),
    )


def source_status(source: Source, state: SourceState | None, now: datetime) -> SourceStatus:
    runs = SourceRun.objects.filter(source=source)
    last = runs.order_by("-started_at").first()
    recent = runs.filter(started_at__gte=now - timedelta(days=1))
    paused = state is not None and state.paused_until is not None and state.paused_until > now
    return SourceStatus(
        source=source,
        paused=paused,
        pause_reason=state.pause_reason if state and paused else "",
        paused_until=state.paused_until if state and paused else None,
        consecutive_failures=state.consecutive_failures if state else 0,
        last_run_at=last.started_at if last else None,
        last_outcome=ReadingOutcome(last.outcome) if last else None,
        last_error=last.error if last else "",
        runs_last_day=recent.count(),
        failures_last_day=recent.exclude(
            outcome__in=(ReadingOutcome.OK, ReadingOutcome.RUNNING)
        ).count(),
        last_success_at=(
            runs.filter(outcome=ReadingOutcome.OK)
            .order_by("-started_at")
            .values_list("started_at", flat=True)
            .first()
        ),
    )


@router.get("", response=OperationsOut)
@demo_denied
def operations(request: HttpRequest) -> OperationsOut:
    require_owner(request)
    now = timezone.now()
    return OperationsOut(
        now=now,
        tasks=[
            task_status(name, spec["interval"], now)
            for name, spec in sorted(settings.SCHEDULED_TASKS.items())
        ],
        # Only the sources that have been asked at least once: one never used has no state.
        sources=[
            source_status(Source(state.source), state, now)
            for state in SourceState.objects.order_by("source")
        ],
    )
