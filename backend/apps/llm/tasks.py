"""Scheduled work on the model gateway."""

from __future__ import annotations

from celery import shared_task

from apps.llm import budget
from apps.operations.runs import recorded


@shared_task(name="llm.check_budget")
def check_budget() -> None:
    with recorded("llm.check_budget") as counts:
        counts.update(budget.check())
