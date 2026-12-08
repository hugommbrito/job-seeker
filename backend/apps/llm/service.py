"""Run one model task for one user and one entity, recording it whatever happens.

The order is what makes it safe and cheap:

1. In the user's tenant context: return the stored answer if this exact input was answered
   before (a retried task never pays twice), or stop if the account may not call the model, has
   reached its daily limit, or the task has reached its own for the call's origin.
2. Outside any tenant context: the network call, because a tenant context is an open
   transaction.
3. In the tenant context again: store the outcome and the validated answer, before the caller
   acts on it.

Nothing here raises for a model failure. The caller gets an outcome and leaves the item marked
as not evaluated when it is not OK (project rule 8).
"""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass, replace
from datetime import timedelta
from typing import cast

import pydantic
from django.db import IntegrityError, transaction
from django.db.models import QuerySet
from django.utils import timezone

from apps.accounts.models import Role, User
from apps.llm import budget
from apps.llm import gateway as gateway_module
from apps.llm.config import EMBEDDER, Spec, daily_calls_per_user, per_day, spec_for
from apps.llm.gateway import Gateway, GatewayRequest, GatewayResult, WebSearch
from apps.llm.models import BILLED, CallOutcome, LlmCall, Origin
from apps.llm.pricing import estimate
from apps.tenancy.context import tenant_context

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ModelTask:
    """What a task sends: its name in LLM_TASKS, a prompt version, a system prompt, a schema."""

    name: str
    prompt_version: str
    system: str
    output: type[pydantic.BaseModel]


@dataclass(frozen=True)
class TaskResult[OutputT: pydantic.BaseModel]:
    outcome: CallOutcome
    output: OutputT | None
    call_id: int | None
    # True when the stored answer was reused and no call was made.
    reused: bool = False


def input_hash(task: ModelTask, content: str) -> str:
    """Identifies an input: the prompt, the content and the schema asked for."""
    canonical = json.dumps(
        {
            "system": task.system,
            "content": content,
            "schema": task.output.model_json_schema(),
        },
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


# The reason recorded when a task's own limit, not the account's, held a call back.
TASK_LIMIT = "over_task_limit"


def counted_today() -> QuerySet[LlmCall]:
    """In a tenant context: the calls of the last 24 hours that the daily limits count. An
    embedding batch is not one: it has its own allowance of texts and is never held back here."""
    since = timezone.now() - timedelta(days=1)
    return LlmCall.objects.filter(created_at__gte=since, outcome__in=BILLED).exclude(task=EMBEDDER)


def calls_left(task: str, origin: Origin) -> int | None:
    """In a tenant context: how many more calls the task's own limit allows for this origin in
    the last 24 hours; None when it has no limit of its own. The account's limit is apart."""
    limit = per_day(task, origin)
    if limit is None:
        return None
    return max(0, limit - counted_today().filter(task=task, origin=origin).count())


def _refusal(user_id: int, task: str, origin: Origin) -> tuple[CallOutcome, str] | None:
    """Why this user may not call the model now, with the reason to record, or None. Runs in
    the user's tenant context."""
    role = User.objects.filter(pk=user_id).values_list("role", flat=True).first()
    if role is None or role == Role.DEMO:
        # The guest's data is synthetic and its budget is nobody's.
        return CallOutcome.DENIED, CallOutcome.DENIED.value
    if counted_today().count() >= daily_calls_per_user():
        return CallOutcome.OVER_BUDGET, CallOutcome.OVER_BUDGET.value
    if calls_left(task, origin) == 0:
        # The same outcome as the account's limit, so every caller already leaves the work
        # waiting for the next day; the reason says which limit it was.
        return CallOutcome.OVER_BUDGET, TASK_LIMIT
    return None


def _store(
    task: ModelTask,
    entity: tuple[str, int],
    digest: str,
    result: GatewayResult,
    spec: Spec,
    origin: Origin,
) -> LlmCall:
    usage = result.usage
    call = LlmCall(
        task=task.name,
        origin=origin,
        entity_type=entity[0],
        entity_id=entity[1],
        prompt_version=task.prompt_version,
        input_hash=digest,
        model=result.model,
        alias=spec.alias,
        effort=spec.effort,
        outcome=result.outcome,
        response=result.output.model_dump(mode="json") if result.output is not None else None,
        error=result.error,
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
        cache_creation_input_tokens=usage.cache_creation_input_tokens,
        cache_read_input_tokens=usage.cache_read_input_tokens,
        estimated_cost_usd=(
            estimate(
                result.model,
                input_tokens=usage.input_tokens,
                output_tokens=usage.output_tokens,
                cache_write=usage.cache_creation_input_tokens,
                cache_read=usage.cache_read_input_tokens,
                web_searches=usage.web_search_requests,
            )
            if result.outcome in BILLED
            else None
        ),
        latency_ms=result.latency_ms,
    )
    try:
        with transaction.atomic():
            call.save()
    except IntegrityError:
        # A concurrent run of the same task stored an answer for this input first. That answer
        # is the one used; this call is kept for its cost, without its answer.
        call.pk = None
        call.outcome = CallOutcome.DUPLICATE
        call.response = None
        call.save()
        return LlmCall.objects.get(
            task=task.name,
            entity_type=entity[0],
            entity_id=entity[1],
            prompt_version=task.prompt_version,
            input_hash=digest,
            outcome=CallOutcome.OK,
            alias=spec.alias,
            effort=spec.effort,
        )
    return call


def ask(
    task: ModelTask,
    content: str,
    *,
    model: str | None = None,
    gateway: Gateway | None = None,
    spec: Spec | None = None,
    web_search: WebSearch | None = None,
) -> GatewayResult:
    """One call to the gateway for ``task``: nothing is read, stored or counted here.

    ``run_task`` is how the app calls a model. This is the call inside it, on its own, for the
    one caller that must not reuse a stored answer: the evaluation, which asks the same thing
    several times to see how much the answer moves. ``model`` replaces the task's alias, so a
    cheaper model can be tried without changing what the app itself uses. ``gateway`` replaces
    the configured one, for a replay that answers some inputs from a script.
    """
    gateway = gateway or gateway_module.get_gateway()
    if gateway is None:
        return GatewayResult(CallOutcome.UNAVAILABLE, error="no_gateway")
    spec = spec or spec_for(task.name)
    return gateway.run(
        GatewayRequest(
            model=model or spec.alias,
            system=task.system,
            content=content,
            output=task.output,
            effort=spec.effort,
            max_tokens=spec.max_tokens,
            timeout=spec.timeout,
            web_search=web_search,
        )
    )


def run_task[OutputT: pydantic.BaseModel](
    *,
    user_id: int,
    task: ModelTask,
    entity: tuple[str, int],
    content: str,
    origin: Origin,
    gateway: Gateway | None = None,
    alias: str | None = None,
    effort: str | None = None,
    web_search: WebSearch | None = None,
) -> TaskResult[OutputT]:
    """Run ``task`` over ``content`` for ``user_id``. Call it outside any tenant context.

    ``origin`` says who started the work the call is for: the schedule, or a person (and a retry
    of what a person asked for is still theirs). The task's own daily limit for that origin
    holds the call back, inside the account's (ADR 0058).
    ``gateway`` replaces the configured one (``apps.mail.replay``); everything else, the daily
    limit and the record of the call included, is the same. ``alias`` asks another of the
    gateway's aliases than the task's, for the owner trying one call on a candidate model; it is
    recorded under that alias, and a pause of the task does not hold back an explicit trial.
    ``effort`` asks another effort than the task's, for the same trial. ``web_search`` is for
    the office lookup alone (ADR 0057); its sites must also be named in ``content``, so that
    the input's hash covers them."""
    digest = input_hash(task, content)
    output_type = cast(type[OutputT], task.output)
    # Read once, so that what is asked and what is recorded agree if the owner changes it now.
    spec = spec_for(task.name)
    if alias is not None:
        spec = replace(spec, alias=alias, paused=False)
    if effort is not None:
        spec = replace(spec, effort=effort)

    with tenant_context(user_id):
        # An answer to the same input from the same alias at the same effort costs nothing to use
        # again. One from another alias or effort is not reused: after the owner changes a task's
        # model, judging a posting again asks the new model, and a trial at another effort is
        # asked again.
        stored = LlmCall.objects.filter(
            task=task.name,
            entity_type=entity[0],
            entity_id=entity[1],
            prompt_version=task.prompt_version,
            input_hash=digest,
            outcome=CallOutcome.OK,
            alias__in=spec.aliases_of_record,
            effort__in=spec.efforts_of_record,
        ).first()
        if stored is not None and stored.response is not None:
            return TaskResult(
                CallOutcome.OK, output_type.model_validate(stored.response), stored.pk, reused=True
            )
        refusal = (
            (CallOutcome.PAUSED, CallOutcome.PAUSED.value)
            if spec.paused
            else _refusal(user_id, task.name, origin)
        )
        if refusal is not None:
            outcome, reason = refusal
            call = _store(task, entity, digest, GatewayResult(outcome, error=reason), spec, origin)
            return TaskResult(outcome, None, call.pk)

    result = ask(task, content, gateway=gateway, spec=spec, web_search=web_search)

    with tenant_context(user_id):
        call = _store(task, entity, digest, result, spec, origin)
    # The task, the outcome and the reason only: never the content or the answer.
    logger.info("llm call %s: %s %s %s", call.pk, task.name, call.outcome, call.error)
    if call.outcome == CallOutcome.ERROR:
        # No credit left or the budget spent fails every call, for everyone, until an owner acts.
        budget.tell_if_blocked(call.error)
    output = output_type.model_validate(call.response) if call.outcome == CallOutcome.OK else None
    return TaskResult(CallOutcome(call.outcome), output, call.pk)
