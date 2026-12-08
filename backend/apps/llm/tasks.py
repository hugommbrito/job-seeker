"""Work on the model gateway: its budget on a schedule, and a trial when the owner asks for one."""

from __future__ import annotations

import logging

from celery import shared_task

from apps.llm import budget
from apps.llm.models import LlmCall, Origin
from apps.llm.rebuild import task_and_content, web_search_of
from apps.llm.service import run_task
from apps.operations.runs import recorded
from apps.tenancy.context import tenant_context

logger = logging.getLogger(__name__)


@shared_task(name="llm.check_budget")
def check_budget() -> None:
    with recorded("llm.check_budget") as counts:
        counts.update(budget.check())


@shared_task(name="llm.try_call", soft_time_limit=4 * 60, time_limit=5 * 60)
def try_call(user_id: int, call_id: int, alias: str, effort: str | None = None) -> None:
    """Send what a call sent to another of the gateway's aliases, and record the answer beside
    it: same task, same source, same input, another alias, at the effort given or the task's. A
    real call, paid for and counted in the person's daily limit; an answer already given by that
    alias at that effort to that input is reused."""
    with tenant_context(user_id):
        call = LlmCall.objects.filter(pk=call_id).first()
        built = task_and_content(call) if call is not None else None
        entity = (call.entity_type, call.entity_id) if call is not None else None
        search = web_search_of(call) if call is not None else None
    if built is None or entity is None:
        logger.info("trial of call %s: nothing to send", call_id)
        return
    task, content = built
    run_task(
        user_id=user_id,
        task=task,
        entity=entity,
        content=content,
        # The owner asked for it, whoever started the call it tries.
        origin=Origin.ASKED,
        alias=alias,
        effort=effort,
        web_search=search,
    )
