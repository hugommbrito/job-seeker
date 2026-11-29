"""Reading the boards that are due, one at a time, and telling the owner when a source stops.

When a board is due is a column on its company, not a timer in the scheduler: the scheduler
forgets everything at each deploy, and "every six hours from whenever it last started" would
mean never on a week with a deploy a day. The scheduled task only asks, often, "what is due?".
"""

from __future__ import annotations

import dataclasses
import logging
import random
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Protocol

from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone

from apps.accounts.models import Role, User
from apps.companies.models import AtsType, Company
from apps.notifications.service import notify
from apps.sources import breaker as breakers
from apps.sources.breaker import Breaker, SourcePaused
from apps.sources.connectors import BOARD_SOURCES
from apps.sources.connectors.base import (
    BoardReading,
    BoardSource,
    FormatChanged,
    NormalisedPosting,
    Unparsable,
)
from apps.sources.http import PoliteClient, SourceHttpError
from apps.sources.ingest import store_reading
from apps.sources.linking import link_duplicates
from apps.sources.models import RunKind, RunOutcome, Source, SourceRun, SourceState
from apps.tenancy.context import tenant_context

logger = logging.getLogger(__name__)

# Boards read in one run of the task. With a few seconds between requests this stays well
# inside the task's time limit, and forty boards are all read within the hour they fall due.
BOARDS_PER_RUN = 12
# While a board is being read, it is not due for anyone else.
LEASE = timedelta(minutes=20)
# Added to a board's interval, so boards do not all fall due in the same minute for ever.
POLL_JITTER = timedelta(minutes=30)
MAX_UNPARSABLE_KEPT = 50


def _paused_sources(now: datetime) -> dict[str, datetime]:
    return {
        state.source: state.paused_until
        for state in SourceState.objects.filter(paused_until__gt=now)
        if state.paused_until is not None
    }


def claim_due(now: datetime, limit: int = BOARDS_PER_RUN) -> list[Company]:
    """Take the boards that are due, so that a second run at the same moment takes others."""
    with transaction.atomic():
        due = list(
            Company.objects.select_for_update(skip_locked=True)
            .filter(active=True)
            .exclude(ats_type=AtsType.NONE)
            # A paused source's boards are left alone, not tried and refused every run.
            .exclude(ats_type__in=_paused_sources(now))
            .filter(Q(next_poll_at__isnull=True) | Q(next_poll_at__lte=now))
            .order_by(F("next_poll_at").asc(nulls_first=True), "id")[:limit]
        )
        Company.objects.filter(pk__in=[company.pk for company in due]).update(
            next_poll_at=now + LEASE
        )
    return due


class Paced(Protocol):
    """What the pacing needs to know of a source."""

    name: str
    min_interval: timedelta
    jitter: timedelta


class Reading(Protocol):
    postings: list[NormalisedPosting]
    unparsable: list[Unparsable]


def recorded_read[ReadingT: Reading](
    source: Paced,
    request: Callable[[], ReadingT],
    *,
    board: str = "",
    kind: str = RunKind.POLL,
    company: Company | None = None,
) -> tuple[SourceRun, ReadingT | None]:
    """One request to a source, in its turn, recorded whatever happens."""
    run = SourceRun.objects.create(
        source=source.name, board=board, company=company, kind=kind, started_at=timezone.now()
    )
    reading: ReadingT | None = None
    try:
        reading = Breaker(source.name, min_interval=source.min_interval, jitter=source.jitter).run(
            request
        )
    except SourcePaused as paused:
        run.outcome, run.error = RunOutcome.PAUSED, paused.reason
    except FormatChanged as changed:
        run.outcome, run.error = RunOutcome.CHANGED, changed.detail[:100]
    except SourceHttpError as failure:
        run.outcome, run.error = RunOutcome.ERROR, failure.reason[:100]
    else:
        run.outcome = RunOutcome.OK
        run.counts = {"fetched": len(reading.postings), "unparsable": len(reading.unparsable)}
        run.unparsable = [
            dataclasses.asdict(entry) for entry in reading.unparsable[:MAX_UNPARSABLE_KEPT]
        ]
    run.finished_at = timezone.now()
    run.save()
    return run, reading


def read_board(
    source: BoardSource,
    slug: str,
    http: PoliteClient,
    *,
    kind: str = RunKind.POLL,
    company: Company | None = None,
) -> tuple[SourceRun, BoardReading | None]:
    return recorded_read(
        source, lambda: source.read_board(slug, http), board=slug, kind=kind, company=company
    )


def poll_board(company: Company, http: PoliteClient) -> SourceRun:
    source = BOARD_SOURCES[company.ats_type]
    run, reading = read_board(source, company.ats_slug, http, company=company)
    now = timezone.now()
    if reading is not None:
        run.counts = {**run.counts, **store_reading(company, source.name, reading, now)}
        # A posting an aggregator showed first may now have its original on this board.
        run.counts["linked"] = link_duplicates(company)
        run.save(update_fields=["counts"])
    if run.outcome == RunOutcome.PAUSED:
        # Due again when the pause ends, or at the next run when the source was only busy.
        until = _paused_sources(now).get(source.name, now)
        Company.objects.filter(ats_type=company.ats_type, next_poll_at__lte=now + LEASE).update(
            next_poll_at=until
        )
    else:
        # A board that failed is not asked again any sooner than one that answered.
        again = now + source.refresh_every + POLL_JITTER * random.random()  # noqa: S311
        Company.objects.filter(pk=company.pk).update(next_poll_at=again)
    logger.info("board %s of %s: %s %s", company.pk, source.name, run.outcome, run.error)
    return run


def poll_due(http: PoliteClient, now: datetime | None = None) -> dict[str, int]:
    """Read every board that is due. Outside any transaction: each read is a network call."""
    counts = {"boards": 0, "ok": 0, "failed": 0, "paused": 0, "new": 0, "closed": 0}
    stopped: set[str] = set()
    for company in claim_due(now or timezone.now()):
        if company.ats_type in stopped:
            continue
        run = poll_board(company, http)
        counts["boards"] += 1
        if run.outcome == RunOutcome.OK:
            counts["ok"] += 1
            counts["new"] += run.counts.get("new", 0)
            counts["closed"] += run.counts.get("closed", 0)
        elif run.outcome == RunOutcome.PAUSED:
            counts["paused"] += 1
            stopped.add(company.ats_type)
        else:
            counts["failed"] += 1
    return counts


_REASONS = {
    "http_429": "it answered 429, too many requests",
    "http_403": "it answered 403, refused",
    "failures": "it failed three times in a row",
}


def alert_paused() -> int:
    """Tell each owner, once per pause, that a source has stopped being read."""
    told = 0
    owners = list(User.objects.filter(role=Role.OWNER).values_list("pk", flat=True))
    for state in breakers.newly_paused():
        label = Source(state.source).label
        reason = _REASONS.get(state.pause_reason, "it is not answering as expected")
        until = state.paused_until
        for owner_id in owners:
            with tenant_context(owner_id):
                notify(
                    kind="source_paused",
                    dedupe_key=f"source_paused:{state.source}:{state.paused_at:%Y%m%dT%H%M%S}",
                    title=f"{label} is paused",
                    body=(
                        f"Postings from {label} are not being collected: {reason}. It will be "
                        f"tried again after {until:%Y-%m-%d %H:%M} UTC."
                    ),
                    link="/operations",
                )
        told += 1
    return told
