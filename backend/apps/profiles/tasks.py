"""Scheduled work on what people follow."""

from __future__ import annotations

from celery import shared_task

from apps.accounts.models import Role, User
from apps.operations.runs import recorded
from apps.profiles import tagging


@shared_task(name="profiles.suggest_tags")
def suggest_tags() -> None:
    with recorded("profiles.suggest_tags") as counts:
        counts.update({"users": 0, "calls": 0, "companies": 0, "suggested": 0})
        # The guest's companies are made up, and its calls are refused anyway.
        for user_id in User.objects.exclude(role=Role.DEMO).values_list("pk", flat=True):
            done = tagging.suggest_for(user_id)
            counts["users"] += 1
            for name, value in done.items():
                counts[name] += value
