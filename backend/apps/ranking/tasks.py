"""Scheduled ranking: every person's postings, filtered and compared with their tracks."""

from __future__ import annotations

import logging

import pydantic
from celery import shared_task

from apps.accounts.models import Role, User
from apps.llm.embeddings import get_embedder
from apps.operations.runs import recorded
from apps.ranking import pipeline

logger = logging.getLogger(__name__)


@shared_task(name="ranking.rank")
def rank_everyone() -> None:
    with recorded("ranking.rank") as counts:
        embedder = get_embedder()
        counts.update({"users": 0, "invalid_settings": 0, "postings": 0, "eliminated": 0})
        if embedder is None:
            counts["no_embedder"] = 1
        # The guest follows nothing and has no searches, so there is nothing of theirs to rank.
        for user_id in User.objects.exclude(role=Role.DEMO).values_list("pk", flat=True):
            try:
                result = pipeline.rank(user_id, embedder)
            except pydantic.ValidationError:
                # Stored weights the scorer does not know. Said, not papered over with the
                # defaults: the person fixes them in Settings.
                logger.warning("user %s: ranking settings are invalid; not ranked", user_id)
                counts["invalid_settings"] += 1
                continue
            counts["users"] += 1
            for name in ("postings", "eliminated"):
                counts[name] += result[name]
            counts["embedded"] = counts.get("embedded", 0) + result["embedded"]
