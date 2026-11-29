"""Scheduled ranking: every person's postings, filtered and compared with their tracks."""

from __future__ import annotations

import logging

import pydantic
from celery import shared_task
from django.conf import settings

from apps.accounts.models import Role, User
from apps.llm.embeddings import get_embedder
from apps.notifications.tasks import deliver_user
from apps.operations.runs import recorded
from apps.ranking import judging, pipeline
from apps.sources.http import PoliteClient

logger = logging.getLogger(__name__)


@shared_task(name="ranking.rank")
def rank_everyone() -> None:
    with recorded("ranking.rank") as counts:
        embedder = get_embedder()
        counts.update(
            {"users": 0, "invalid_settings": 0, "postings": 0, "eliminated": 0, "embedded": 0}
        )
        counts.update({"judged": 0, "not_evaluated": 0})
        if embedder is None:
            counts["no_embedder"] = 1
        http = PoliteClient()
        try:
            # The guest follows nothing and has no searches: nothing of theirs to rank.
            for user_id in User.objects.exclude(role=Role.DEMO).values_list("pk", flat=True):
                try:
                    ranked = pipeline.rank(user_id, embedder)
                    judged = judging.judge(user_id, http, settings.DEFAULT_CURRENCY)
                except pydantic.ValidationError:
                    # Stored weights the scorer does not know. Said, not papered over with the
                    # defaults: the person fixes them in Settings.
                    logger.warning("user %s: ranking settings are invalid; not ranked", user_id)
                    counts["invalid_settings"] += 1
                    continue
                counts["users"] += 1
                for name in ("postings", "eliminated", "embedded"):
                    counts[name] += ranked[name]
                counts["eliminated"] += judged["eliminated"]
                for name in ("judged", "not_evaluated"):
                    counts[name] += judged[name]
                if judged["alerts"]:
                    # Not left for the next scheduled delivery: an alert is meant to be prompt.
                    deliver_user.delay(user_id)
                    counts["alerts"] = counts.get("alerts", 0) + judged["alerts"]
        finally:
            http.close()
