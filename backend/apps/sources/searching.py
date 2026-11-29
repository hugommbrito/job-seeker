"""Running the searches people saved, against the aggregator, when each is due.

A search belongs to one person and its words never leave their rows: the run recorded in the
shared `source_runs` table names the source and counts, not the question. The postings that
come back are shared, and a per-user match says who may see each.

Like a board, a search has its due time in the database. The scheduled task only asks, often,
which searches are due.
"""

from __future__ import annotations

import logging
import random
from datetime import datetime, timedelta
from functools import partial

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.accounts.models import Role, User
from apps.postings.models import JobPosting, SalaryOrigin
from apps.postings.services import content_hash
from apps.profiles.models import SavedSearch, SearchMatch
from apps.sources.connectors.adzuna import Adzuna, SearchPage, SearchQuery, credentials
from apps.sources.http import PoliteClient
from apps.sources.linking import company_named, link_duplicates
from apps.sources.models import RunOutcome, Source, SourceRun, SourceState
from apps.sources.polling import recorded_read
from apps.tenancy.context import tenant_context

logger = logging.getLogger(__name__)

ADZUNA = Adzuna()
# Pages asked of one search in one run, newest first. Yesterday's results are already here, so
# two pages a day covers a search that turns up a hundred new postings a day.
PAGES_PER_SEARCH = 2
# While a search is being run, it is not due for a second run of the task.
LEASE = timedelta(hours=1)
RUN_JITTER = timedelta(hours=1)
# A posting no search has returned for this long is closed. A search is not a complete list,
# so one day's absence means nothing; a week of daily runs without it does.
CLOSE_UNSEEN_AFTER = timedelta(days=7)


def requests_left(now: datetime) -> int:
    """How many more requests the day's allowance has room for."""
    used = SourceRun.objects.filter(
        source=Source.ADZUNA, started_at__gte=now - timedelta(days=1)
    ).count()
    return max(0, settings.ADZUNA_MAX_REQUESTS_PER_DAY - used)


def claim_due(now: datetime) -> list[tuple[int, SearchQuery]]:
    """In a tenant context: the person's searches that are due, taken for this run."""
    due = list(
        SavedSearch.objects.select_for_update(skip_locked=True)
        .filter(active=True)
        .filter(Q(next_run_at__isnull=True) | Q(next_run_at__lte=now))
        .order_by("id")
    )
    SavedSearch.objects.filter(pk__in=[search.pk for search in due]).update(next_run_at=now + LEASE)
    return [
        (search.pk, SearchQuery(search.what, search.where, search.max_days_old)) for search in due
    ]


def store_found(page: SearchPage, now: datetime) -> list[int]:
    """Write a page of results to the catalog and return the postings' ids."""
    ids = []
    with transaction.atomic():
        for posting, employer in zip(page.postings, page.companies, strict=True):
            row = JobPosting.objects.filter(
                source=Source.ADZUNA, source_id=posting.source_id
            ).first()
            if row is None:
                row = JobPosting(
                    source=Source.ADZUNA, source_id=posting.source_id, first_seen_at=now
                )
            row.company = company_named(employer)
            row.company_name = employer
            row.title = posting.title
            row.url = posting.url
            row.location_text = posting.location_text
            row.locations = posting.locations
            row.city, row.region, row.country = posting.city, posting.region, posting.country
            row.employment_type = posting.employment_type
            row.description_text = posting.description_text
            row.description_is_snippet = True
            row.content_hash = content_hash(posting.description_text)
            row.published_at = posting.published_at
            if posting.has_salary:
                row.salary_min, row.salary_max = posting.salary_min, posting.salary_max
                row.salary_currency = posting.salary_currency
                row.salary_period = posting.salary_period
                row.salary_origin = SalaryOrigin.STRUCTURED
            row.raw = posting.raw
            row.last_seen_at = now
            row.closed_at = None
            row.save()
            ids.append(row.pk)
    return ids


def _finish(user_id: int, search_id: int, *, error: str, again: datetime, ran: bool) -> None:
    with tenant_context(user_id):
        changes: dict[str, object] = {"last_error": error[:32], "next_run_at": again}
        if ran:
            changes["last_run_at"] = timezone.now()
        SavedSearch.objects.filter(pk=search_id).update(**changes)


def run_search(
    user_id: int, search_id: int, query: SearchQuery, http: PoliteClient, budget: int
) -> tuple[str, int]:
    """Ask the aggregator for one search's newest pages. Returns the outcome and requests made."""
    now = timezone.now()
    found: list[int] = []
    requests = 0
    outcome = RunOutcome.OK
    for number in range(1, PAGES_PER_SEARCH + 1):
        if requests >= budget:
            break
        run, page = recorded_read(ADZUNA, partial(ADZUNA.search, query, number, http))
        requests += 1
        if page is None:
            outcome = RunOutcome(run.outcome)
            if outcome == RunOutcome.PAUSED:
                state = SourceState.objects.filter(source=Source.ADZUNA).first()
                until = state.paused_until if state and state.paused_until else now + LEASE
                _finish(user_id, search_id, error=run.error, again=until, ran=False)
                return outcome, requests
            break
        found += store_found(page, now)
        if not page.more:
            break

    with tenant_context(user_id):
        search = SavedSearch.objects.filter(pk=search_id).first()
        if search is None:  # removed while it was running
            return outcome, requests
        for posting_id in found:
            SearchMatch.objects.update_or_create(
                saved_search=search,
                posting_id=posting_id,
                defaults={"query": query.what, "last_matched_at": now},
                create_defaults={
                    "query": query.what,
                    "first_matched_at": now,
                    "last_matched_at": now,
                },
            )
    for company in {
        posting.company
        for posting in JobPosting.objects.filter(pk__in=found).select_related("company")
        if posting.company is not None
    }:
        link_duplicates(company)

    error = "" if outcome == RunOutcome.OK else run.error
    again = now + ADZUNA.refresh_every + RUN_JITTER * random.random()  # noqa: S311
    _finish(user_id, search_id, error=error, again=again, ran=True)
    return outcome, requests


def close_unseen(now: datetime) -> int:
    """Close what no search has returned for a week, while the source is answering."""
    answering = SourceRun.objects.filter(
        source=Source.ADZUNA, outcome=RunOutcome.OK, started_at__gte=now - timedelta(days=1)
    ).exists()
    if not answering:
        # A source that is down has shown nothing to anyone; its silence closes no posting.
        return 0
    return JobPosting.objects.filter(
        source=Source.ADZUNA, closed_at__isnull=True, last_seen_at__lt=now - CLOSE_UNSEEN_AFTER
    ).update(closed_at=now)


def run_due_searches(http: PoliteClient) -> dict[str, int]:
    """Run every saved search that is due. Outside any tenant context."""
    if credentials() is None:
        return {"not_configured": 1}
    counts = {"searches": 0, "ok": 0, "failed": 0, "waiting": 0, "requests": 0}
    now = timezone.now()
    budget = requests_left(now)
    paused = False
    # The guest's searches are synthetic, and the allowance is nobody's to spend on them.
    for user_id in User.objects.exclude(role=Role.DEMO).values_list("pk", flat=True):
        with tenant_context(user_id):
            due = claim_due(now)
        for search_id, query in due:
            if paused or budget <= 0:
                # Not asked this time: due again at the next run, with nothing recorded.
                _finish(user_id, search_id, error="", again=now, ran=False)
                counts["waiting"] += 1
                continue
            outcome, requests = run_search(user_id, search_id, query, http, budget)
            budget -= requests
            counts["requests"] += requests
            counts["searches"] += 1
            counts["ok" if outcome == RunOutcome.OK else "failed"] += 1
            paused = outcome == RunOutcome.PAUSED
    counts["closed"] = close_unseen(timezone.now())
    return counts
