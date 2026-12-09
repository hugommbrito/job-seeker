"""The owner's settings for the model tasks: which alias, what effort, paused or not, the daily
limits, and judging again with a newly chosen model.

The owner only, and never the guest. A change of model is free (ADR 0050): the page shows the
last evaluation of the alias chosen and asks for confirmation, and every change is recorded.
"""

from __future__ import annotations

import math
from datetime import datetime
from decimal import Decimal
from typing import Any

import pydantic
from django.conf import settings
from django.db import transaction
from django.db.models import Avg, OuterRef, Q, Subquery
from django.http import HttpRequest
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja import Router, Schema, Status
from ninja.errors import HttpError

from apps.accounts.demo import demo_denied
from apps.llm import config
from apps.llm.api import ChangeOut, change_out, is_owner
from apps.llm.config import LimitSetting, TaskSetting, spec_for
from apps.llm.models import (
    AiSettingChange,
    CallOutcome,
    EvalResult,
    GatewayBudget,
    LlmCall,
    Origin,
)
from apps.llm.pricing import estimate
from apps.llm.rebuild import task_and_content
from apps.llm.registry import AI_TASKS
from apps.llm.tasks import try_call
from apps.profiles.models import Profile
from apps.profiles.settings import SoftSettings
from apps.ranking.judging import PROMPT_VERSION, STANDING_VERSIONS
from apps.ranking.models import PostingScore, ScoreStage
from apps.ranking.pipeline import within_reach
from apps.tenancy.context import current_user_id

router = Router(tags=["ai"])

JUDGE = "fit-judge"


class AliasOut(Schema):
    alias: str
    model: str
    # Whether the worker's key may call it, from the gateway's last answer; none when unknown.
    allowed: bool | None


class EvalOut(Schema):
    decision: str
    undecided: list[str]
    max_drop: float
    cases: int
    set_name: str
    ran_at: datetime


class PerDaySettingOut(Schema):
    # "automatic" (the schedule) or "asked" (a person).
    origin: str
    # None: no limit of its own, only the account's.
    limit: int | None
    default: int | None


class TaskSettingOut(Schema):
    name: str
    label: str
    alias: str
    effort: str
    paused: bool
    default_alias: str
    default_effort: str
    # The task's output limit. Thinking counts toward it, so the client can say when an effort
    # risks spending all of it before the answer starts.
    max_tokens: int
    # The last evaluation of each alias tried for this task, by alias.
    evaluations: dict[str, EvalOut]
    # Its own daily limits, for each origin its calls can have.
    per_day: list[PerDaySettingOut]


class LimitSettingsOut(Schema):
    daily_calls: int
    default_daily_calls: int


class SettingsOut(Schema):
    tasks: list[TaskSettingOut]
    aliases: list[AliasOut]
    efforts: list[str]
    limits: LimitSettingsOut
    changes: list[ChangeOut]


class TaskSettingIn(Schema):
    task: str
    # An empty alias or effort goes back to the default from the environment.
    alias: str | None = None
    effort: str | None = None
    paused: bool | None = None


class TaskLimitsIn(Schema):
    task: str
    # Only the limits named change. None goes back to the default from the environment, which
    # for most tasks is no limit of its own.
    automatic_per_day: int | None = None
    asked_per_day: int | None = None

    def named(self) -> dict[str, int | None]:
        return {
            name: getattr(self, name)
            for name in ("automatic_per_day", "asked_per_day")
            if name in self.model_fields_set
        }


class LimitsIn(Schema):
    # None goes back to the default from the environment.
    daily_calls: int | None = None
    # The tasks whose own limits are set; a task left out keeps its own.
    tasks: list[TaskLimitsIn] = []


class RejudgeOut(Schema):
    # The judged postings whose verdicts came from another model than the one set now, or from
    # earlier instructions to the judge that still stand.
    postings: int
    # Of those, the ones judged under earlier instructions.
    older_instructions: int
    alias: str
    model: str
    estimated_cost_usd: Decimal | None
    # At the person's number judged a day; none when nothing is judged.
    days: int | None


class RejudgeIn(Schema):
    # The number the person saw and confirmed: refused when it no longer matches.
    postings: int


class QueuedOut(Schema):
    queued: int


def _owner(request: HttpRequest) -> None:
    if not is_owner(request):
        raise HttpError(403, "Only the owner can change the model settings.")


def _evaluations(task: str) -> dict[str, EvalOut]:
    latest: dict[str, EvalOut] = {}
    for result in EvalResult.objects.filter(task=task).order_by("-ran_at"):
        latest.setdefault(
            result.alias,
            EvalOut(
                decision=result.decision,
                undecided=list(result.undecided),
                max_drop=result.max_drop,
                cases=result.cases,
                set_name=result.set_name,
                ran_at=result.ran_at,
            ),
        )
    return latest


def _settings() -> SettingsOut:
    budget = GatewayBudget.objects.first()
    allowed = set(budget.aliases) if budget and not budget.error else None
    tasks = []
    for name, task in AI_TASKS.items():
        if not task.configurable:
            continue
        spec = spec_for(name)
        tasks.append(
            TaskSettingOut(
                name=name,
                label=task.label,
                alias=spec.alias,
                effort=spec.effort,
                paused=spec.paused,
                default_alias=spec.default_alias,
                default_effort=spec.default_effort,
                max_tokens=spec.max_tokens,
                evaluations=_evaluations(name),
                per_day=[
                    PerDaySettingOut(
                        origin=origin.value,
                        limit=config.per_day(name, origin),
                        default=config.default_per_day(name, origin),
                    )
                    for origin in Origin
                    if origin in task.origins
                ],
            )
        )
    return SettingsOut(
        tasks=tasks,
        aliases=[
            AliasOut(
                alias=alias,
                model=model,
                # An empty list from the gateway means the key may call every alias.
                allowed=None if allowed is None else (not allowed or alias in allowed),
            )
            for alias, model in settings.LLM_GATEWAY_ALIASES.items()
            if alias != config.EMBEDDER
        ],
        efforts=list(settings.LLM_EFFORTS),
        limits=LimitSettingsOut(
            daily_calls=config.daily_calls_per_user(),
            default_daily_calls=settings.LLM_DAILY_CALLS_PER_USER,
        ),
        changes=[change_out(c) for c in AiSettingChange.objects.order_by("-changed_at")[:100]],
    )


@router.get("", response=SettingsOut)
@demo_denied
def read_settings(request: HttpRequest) -> SettingsOut:
    _owner(request)
    return _settings()


@router.patch("/tasks", response=SettingsOut)
@demo_denied
def change_task(request: HttpRequest, payload: TaskSettingIn) -> SettingsOut:
    """Change a task's alias, effort or pause. Takes effect at its next call."""
    _owner(request)
    task = AI_TASKS.get(payload.task)
    if task is None or not task.configurable:
        raise HttpError(404, "No such model task, or not one that can be changed.")
    fields: dict[str, Any] = {}
    if payload.alias is not None:
        fields["alias"] = payload.alias or None
    if payload.effort is not None:
        fields["effort"] = payload.effort or None
    if payload.paused is not None:
        fields["paused"] = payload.paused
    try:
        config.change(f"task:{payload.task}", TaskSetting, fields)
    except pydantic.ValidationError as error:
        raise HttpError(422, "That alias or effort is not one a task can use.") from error
    return _settings()


@router.put("/limits", response=SettingsOut)
@demo_denied
def change_limits(request: HttpRequest, payload: LimitsIn) -> SettingsOut:
    """Set the daily limits for everyone, the account's and each task's own, all or none; an
    empty value goes back to the default."""
    _owner(request)
    for entry in payload.tasks:
        task = AI_TASKS.get(entry.task)
        if task is None or not task.configurable:
            raise HttpError(404, "No such model task, or not one that can be changed.")
        for name, value in entry.named().items():
            if value is not None and Origin(name.removesuffix("_per_day")) not in task.origins:
                raise HttpError(422, f"{task.label} has no calls of that kind to limit.")
    try:
        with transaction.atomic():
            config.change("limits", LimitSetting, {"daily_calls": payload.daily_calls})
            for entry in payload.tasks:
                config.change(f"task:{entry.task}", TaskSetting, entry.named())
    except pydantic.ValidationError as error:
        raise HttpError(422, "A limit is out of range.") from error
    return _settings()


def _stale() -> list[tuple[int, str]]:
    """In a tenant context: the person's judged open postings whose verdict came from a model
    other than the one set for judging now, or from earlier instructions that still stand
    (ADR 0067), with the version each was judged at. One already back in line is not counted."""
    spec = spec_for(JUDGE)
    asked = LlmCall.objects.filter(
        task=JUDGE,
        entity_type="posting_score",
        entity_id=OuterRef("pk"),
        outcome=CallOutcome.OK,
    ).order_by("-id")
    return list(
        PostingScore.objects.filter(
            stage=ScoreStage.JUDGED,
            posting__closed_at__isnull=True,
            prompt_version__in=STANDING_VERSIONS,
        )
        .filter(within_reach())
        .annotate(asked_alias=Subquery(asked.values("alias")[:1]))
        .filter(~Q(asked_alias__in=spec.aliases_of_record) | ~Q(prompt_version=PROMPT_VERSION))
        .values_list("pk", "prompt_version")
    )


def _judged_per_day() -> int | None:
    profile = Profile.objects.filter(user_id=current_user_id()).first()
    try:
        return SoftSettings.model_validate((profile.soft if profile else None) or {}).judged_per_day
    except pydantic.ValidationError:
        return None


def _cost_of_one() -> Decimal | None:
    """What one verdict would cost with the model set now, from the tokens verdicts have used."""
    spec = spec_for(JUDGE)
    usual = LlmCall.objects.filter(task=JUDGE, outcome=CallOutcome.OK).aggregate(
        input_tokens=Avg("input_tokens"),
        output_tokens=Avg("output_tokens"),
        cache_write=Avg("cache_creation_input_tokens"),
        cache_read=Avg("cache_read_input_tokens"),
    )
    if usual["input_tokens"] is None:
        return None
    return estimate(
        spec.model,
        input_tokens=round(usual["input_tokens"]),
        output_tokens=round(usual["output_tokens"]),
        cache_write=round(usual["cache_write"]),
        cache_read=round(usual["cache_read"]),
    )


class TrialIn(Schema):
    alias: str
    # One of the efforts a task can be set to; none asks the task's own.
    effort: str | None = None


class TrialOut(Schema):
    queued: bool


@router.post("/calls/{int:call_id}/try", response={202: TrialOut})
@demo_denied
def try_on(request: HttpRequest, call_id: int, payload: TrialIn) -> Status[TrialOut]:
    """Send one of the owner's own calls to another model, to compare the answers side by side.
    A real call, paid for; the worker makes it, and its answer appears with the call's."""
    _owner(request)
    call = get_object_or_404(LlmCall, pk=call_id)
    if payload.alias not in settings.LLM_GATEWAY_ALIASES or payload.alias == config.EMBEDDER:
        raise HttpError(422, "That is not a model a task can use.")
    if payload.effort is not None and payload.effort not in settings.LLM_EFFORTS:
        raise HttpError(422, "That is not an effort a task can use.")
    if task_and_content(call) is None:
        raise HttpError(409, "What this call sent cannot be built again, so it cannot be tried.")
    user_id = current_user_id()
    alias, effort = payload.alias, payload.effort
    transaction.on_commit(lambda: try_call.delay(user_id, call_id, alias, effort), robust=True)
    return Status(202, TrialOut(queued=True))


@router.get("/rejudge", response=RejudgeOut)
@demo_denied
def rejudge_preview(request: HttpRequest) -> RejudgeOut:
    """How many of the person's judged postings another model, or earlier instructions, judged,
    and what judging them again would cost. Asks nothing."""
    _owner(request)
    spec = spec_for(JUDGE)
    stale = _stale()
    count = len(stale)
    one = _cost_of_one()
    per_day = _judged_per_day()
    return RejudgeOut(
        postings=count,
        older_instructions=sum(version != PROMPT_VERSION for _pk, version in stale),
        alias=spec.alias,
        model=spec.model,
        estimated_cost_usd=(one * count).quantize(Decimal("0.01")) if one is not None else None,
        days=math.ceil(count / per_day) if per_day else None,
    )


@router.post("/rejudge", response=QueuedOut)
@demo_denied
def rejudge(request: HttpRequest, payload: RejudgeIn) -> QueuedOut:
    """Put those postings back in line to be judged by the model set now. They keep their
    score until then, and go through the daily number like any other."""
    _owner(request)
    stale = [pk for pk, _version in _stale()]
    if payload.postings != len(stale):
        raise HttpError(409, "The number of postings changed since you looked. Look again.")
    queued = PostingScore.objects.filter(pk__in=stale, prompt_version__in=STANDING_VERSIONS).update(
        prompt_version="", updated_at=timezone.now()
    )
    return QueuedOut(queued=queued)
