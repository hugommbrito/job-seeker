"""A person's model calls: how many, how they ended, what they cost, and each call on its own.

Every member sees their own calls and no one else's: `llm_calls` is a tenant table, read here in
the request's tenant context. What a call answered is the validated output the app stored; it
came from the model over untrusted text, so the client shows it as text (project rule 6).
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Any

import pydantic
from django.conf import settings
from django.http import HttpRequest
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja import Query, Router, Schema
from ninja.errors import HttpError

from apps.accounts.demo import demo_readable
from apps.accounts.models import Role, User
from apps.llm import dashboard, usage
from apps.llm.config import spec_for
from apps.llm.models import AiSettingChange, CallOutcome, GatewayBudget, LlmCall
from apps.llm.pricing import estimate
from apps.llm.rebuild import rebuild
from apps.llm.registry import AI_TASKS
from apps.profiles.models import Profile
from apps.profiles.settings import SoftSettings
from apps.tenancy.context import current_user_id

router = Router(tags=["ai"])


class TotalsOut(Schema):
    calls: int
    billed: int
    answered: int
    failed: int
    not_sent: int
    by_outcome: dict[str, int]
    errors: dict[str, int]
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int
    cost_usd: Decimal
    cache_hit_rate: float | None
    cost_per_answer: Decimal | None
    average_latency_ms: int | None
    last_call_at: datetime | None


class PerDayOut(Schema):
    # Who starts the work: "automatic" (the schedule) or "asked" (a person).
    origin: str
    # The task's own limit in any 24 hours for this origin; none when only the account's holds.
    limit: int | None
    used: int


class TaskOut(Schema):
    name: str
    label: str
    purpose: str
    # Scheduled tasks that make these calls; empty when only a person's action does.
    operations: list[str]
    configurable: bool
    alias: str
    # The model behind the alias, as the gateway's configuration names it.
    model: str
    effort: str
    paused: bool
    # The task's own daily limits, one for each origin its calls can have. Empty for the
    # embedder, which has an allowance of texts instead and is not counted in the daily limit.
    per_day: list[PerDayOut]
    last_day: TotalsOut
    last_month: TotalsOut


class LimitsOut(Schema):
    # Every task together; each task's own limits are on the task.
    daily_calls: int
    daily_calls_used: int
    # The person's own number of postings judged a day; none while their settings are invalid.
    judged_per_day: int | None


class BudgetOut(Schema):
    """The gateway key's spend against its budget: shared by everyone, since the key is."""

    spend_usd: Decimal | None
    max_budget_usd: Decimal | None
    resets_at: datetime | None
    checked_at: datetime
    # Why the last check could not read it, machine-readable; empty when it did.
    error: str


class ChangeOut(Schema):
    key: str
    field: str
    before: Any
    after: Any
    changed_at: datetime


class AiOut(Schema):
    now: datetime
    last_day: TotalsOut
    limits: LimitsOut
    tasks: list[TaskOut]
    # None until the worker has asked the gateway once.
    budget: BudgetOut | None
    # Whether the person may change the settings: the owner only.
    can_configure: bool


class DayOut(Schema):
    day: date
    answered: int
    failed: int
    not_sent: int
    input_tokens: int
    output_tokens: int
    cost_usd: Decimal


class GroupOut(Schema):
    key: str
    label: str
    calls: int
    billed: int
    answered: int
    failed: int
    not_sent: int
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int
    cost_usd: Decimal


class GroupsOut(Schema):
    task: list[GroupOut]
    model: list[GroupOut]
    # What the work was for: the feed, an application, a CV, a letter, email, …
    work: list[GroupOut]
    origin: list[GroupOut]


class OriginDayOut(Schema):
    day: date
    automatic_calls: int
    asked_calls: int
    automatic_cost_usd: Decimal
    asked_cost_usd: Decimal


class OriginHourOut(Schema):
    # The hour of the day in the person's time zone, 0 to 23.
    hour: int
    automatic: int
    asked: int


class MonthOut(Schema):
    cost_usd: Decimal
    projected_usd: Decimal | None
    day: int
    days_in_month: int


class DashboardOut(Schema):
    days: int
    first_day: date
    last_day: date
    totals: TotalsOut
    # The same number of days just before, to compare.
    previous: TotalsOut
    month: MonthOut
    daily: list[OriginDayOut]
    hours: list[OriginHourOut]
    groups: GroupsOut


class HistoryOut(Schema):
    task: str | None
    days: list[DayOut]
    # The task's setting changes in the same days, to read the history beside them.
    changes: list[ChangeOut]


def change_out(change: AiSettingChange) -> ChangeOut:
    return ChangeOut(
        key=change.key,
        field=change.field,
        before=change.before,
        after=change.after,
        changed_at=change.changed_at,
    )


class CallOut(Schema):
    id: int
    task: str
    created_at: datetime
    model: str
    # The effort the call asked for; empty on calls made before it was recorded.
    effort: str
    outcome: CallOutcome
    error: str
    prompt_version: str
    # What the call was about: a posting, a message, a build… by its kind and id.
    entity_type: str
    entity_id: int
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int
    cost_usd: Decimal | None
    latency_ms: int | None


class CallsOut(Schema):
    items: list[CallOut]
    # Pass as `before` for the next, older page; none at the end.
    next_before: int | None


class PromptOut(Schema):
    # identical: built again and proven, by its hash, to be exactly what was sent. changed: what
    # would be sent today, the source or the instructions having changed. gone: its source was
    # deleted. not_rebuildable: a kind of call that is not one source's prompt.
    status: str
    system: str
    content: str
    output: str
    note: str


class AlternativeOut(Schema):
    """Another answer about the same source: from a trial on another model, or an earlier call."""

    id: int
    alias: str
    model: str
    effort: str
    created_at: datetime
    cost_usd: Decimal | None
    # Whether it was asked exactly the same input as this call.
    same_input: bool
    response: dict[str, Any] | None


class CallDetail(CallOut):
    # The gateway alias the call asked for; empty on calls made before it was recorded.
    alias: str
    # The validated answer the app stored, when the call was answered.
    response: dict[str, Any] | None
    # What was sent, built again from its source (apps.llm.rebuild). Untrusted text throughout.
    prompt: PromptOut
    # Other answered calls of the same task about the same source, newest first.
    alternatives: list[AlternativeOut]
    # What sending this call's input to each alias would cost, from this call's tokens. A trial at
    # another effort writes more or fewer tokens, so this is a guide, not a quote.
    trial_costs: dict[str, Decimal | None]


def _totals(totals: usage.Totals) -> TotalsOut:
    return TotalsOut(
        calls=totals.calls,
        billed=totals.billed,
        answered=totals.answered,
        failed=totals.failed,
        not_sent=totals.not_sent,
        by_outcome=totals.by_outcome,
        errors=totals.errors,
        input_tokens=totals.input_tokens,
        output_tokens=totals.output_tokens,
        cache_read_tokens=totals.cache_read_tokens,
        cache_write_tokens=totals.cache_write_tokens,
        cost_usd=totals.cost_usd,
        cache_hit_rate=totals.cache_hit_rate,
        cost_per_answer=totals.cost_per_answer,
        average_latency_ms=totals.average_latency_ms,
        last_call_at=totals.last_call_at,
    )


def _task_out(name: str, now: datetime, limits: usage.Limits) -> TaskOut:
    task, spec = AI_TASKS[name], spec_for(name)
    return TaskOut(
        name=name,
        label=task.label,
        purpose=task.purpose,
        operations=list(task.operations),
        configurable=task.configurable,
        alias=spec.alias,
        model=spec.model,
        effort=spec.effort,
        paused=spec.paused,
        per_day=[
            PerDayOut(origin=entry.origin.value, limit=entry.limit, used=entry.used)
            for entry in limits.tasks
            if entry.task == name
        ],
        last_day=_totals(usage.totals(name, now - timedelta(days=1))),
        last_month=_totals(usage.totals(name, now - timedelta(days=30))),
    )


def _judged_per_day() -> int | None:
    profile = Profile.objects.filter(user_id=current_user_id()).first()
    try:
        return SoftSettings.model_validate((profile.soft if profile else None) or {}).judged_per_day
    except pydantic.ValidationError:
        return None


def _known(task: str | None) -> str | None:
    if task is not None and task not in AI_TASKS:
        raise HttpError(404, "No such model task.")
    return task


def is_owner(request: HttpRequest) -> bool:
    user = request.user
    return isinstance(user, User) and user.role == Role.OWNER


def _call_out(call: LlmCall) -> dict[str, Any]:
    return {
        "id": call.pk,
        "task": call.task,
        "created_at": call.created_at,
        "model": call.model,
        "effort": call.effort,
        "outcome": CallOutcome(call.outcome),
        "error": call.error,
        "prompt_version": call.prompt_version,
        "entity_type": call.entity_type,
        "entity_id": call.entity_id,
        "input_tokens": call.input_tokens,
        "output_tokens": call.output_tokens,
        "cache_read_tokens": call.cache_read_input_tokens,
        "cache_write_tokens": call.cache_creation_input_tokens,
        "cost_usd": call.estimated_cost_usd,
        "latency_ms": call.latency_ms,
    }


@router.get("", response=AiOut)
@demo_readable
def overview(request: HttpRequest) -> AiOut:
    """Every model task with the person's last day and month of calls, and their limits."""
    now = timezone.now()
    limits = usage.limits(now)
    return AiOut(
        now=now,
        last_day=_totals(usage.totals(None, now - timedelta(days=1))),
        limits=LimitsOut(
            daily_calls=limits.daily_calls,
            daily_calls_used=limits.daily_calls_used,
            judged_per_day=_judged_per_day(),
        ),
        tasks=[_task_out(name, now, limits) for name in AI_TASKS],
        budget=_budget(),
        can_configure=is_owner(request),
    )


def _budget() -> BudgetOut | None:
    row = GatewayBudget.objects.first()
    if row is None:
        return None
    return BudgetOut(
        spend_usd=row.spend_usd,
        max_budget_usd=row.max_budget_usd,
        resets_at=row.resets_at,
        checked_at=row.checked_at,
        error=row.error,
    )


@router.get("/dashboard", response=DashboardOut)
@demo_readable
def dashboard_route(
    request: HttpRequest,
    days: Annotated[int, Query(ge=1, le=90)] = 30,
) -> DashboardOut:
    """The person's calls over a period, compared with the one before it: by day and hour of
    their own time zone, by how they ended, and by task, model, kind of work and origin."""
    if days not in dashboard.PERIODS:
        raise HttpError(422, "A period is 7, 30 or 90 days.")
    found = dashboard.dashboard(days, timezone.now())
    return DashboardOut(
        days=found.days,
        first_day=found.first_day,
        last_day=found.last_day,
        totals=_totals(found.totals),
        previous=_totals(found.previous),
        month=MonthOut(**vars(found.month)),
        daily=[OriginDayOut(**vars(day)) for day in found.daily],
        hours=[OriginHourOut(**vars(hour)) for hour in found.hours],
        groups=GroupsOut(
            **{
                name: [GroupOut(**vars(group)) for group in rows]
                for name, rows in found.groups.items()
            }
        ),
    )


@router.get("/history", response=HistoryOut)
@demo_readable
def history(
    request: HttpRequest,
    task: str | None = None,
    days: Annotated[int, Query(ge=1, le=90)] = 30,
) -> HistoryOut:
    """The person's calls a day at a time, in their own time zone, for one task or all."""
    known = _known(task)
    listed = usage.history(known, days, timezone.now())
    changes = AiSettingChange.objects.filter(
        changed_at__date__gte=listed[0].day - timedelta(days=1)
    ).order_by("changed_at")
    if known:
        changes = changes.filter(key=f"task:{known}")
    return HistoryOut(
        task=known,
        days=[DayOut(**vars(day)) for day in listed],
        changes=[change_out(change) for change in changes],
    )


@router.get("/calls", response=CallsOut)
@demo_readable
def calls(
    request: HttpRequest,
    task: str | None = None,
    before: int | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> CallsOut:
    """The person's calls, newest first, a page at a time."""
    known = _known(task)
    found = LlmCall.objects.order_by("-id")
    if known:
        found = found.filter(task=known)
    if before is not None:
        found = found.filter(id__lt=before)
    page = list(found[: limit + 1])
    more = len(page) > limit
    page = page[:limit]
    return CallsOut(
        items=[CallOut(**_call_out(call)) for call in page],
        next_before=page[-1].pk if more and page else None,
    )


@router.get("/calls/{int:call_id}", response=CallDetail)
@demo_readable
def call_detail(request: HttpRequest, call_id: int) -> CallDetail:
    """One of the person's calls, with what it sent and the answer the app stored."""
    call = get_object_or_404(LlmCall, pk=call_id)
    sent = rebuild(call)
    others = (
        LlmCall.objects.filter(
            task=call.task,
            entity_type=call.entity_type,
            entity_id=call.entity_id,
            outcome=CallOutcome.OK,
        )
        .exclude(pk=call.pk)
        .order_by("-id")[:5]
    )
    return CallDetail(
        **_call_out(call),
        alias=call.alias,
        response=call.response,
        prompt=PromptOut(
            status=sent.status,
            system=sent.system,
            content=sent.content,
            output=sent.output,
            note=sent.note,
        ),
        alternatives=[
            AlternativeOut(
                id=other.pk,
                alias=other.alias,
                model=other.model,
                effort=other.effort,
                created_at=other.created_at,
                cost_usd=other.estimated_cost_usd,
                same_input=other.input_hash == call.input_hash,
                response=other.response,
            )
            for other in others
        ],
        trial_costs={
            alias: estimate(
                model,
                input_tokens=call.input_tokens,
                output_tokens=call.output_tokens,
                cache_write=call.cache_creation_input_tokens,
                cache_read=call.cache_read_input_tokens,
            )
            for alias, model in settings.LLM_GATEWAY_ALIASES.items()
            if alias != "embedder" and call.task != "embedder"
        },
    )
