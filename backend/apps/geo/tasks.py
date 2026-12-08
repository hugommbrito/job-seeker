"""Scheduled work on the map data, and looking an office up on the web when a person asks."""

from __future__ import annotations

import logging

from celery import shared_task
from django.utils import timezone

from apps.accounts.models import Role, User
from apps.companies.models import Company, LookupStatus, OfficeLookup
from apps.geo import web_lookup
from apps.geo.geocoding import get_geocoder
from apps.geo.offices import locate_offices, names_city, search_offices
from apps.llm.gateway import SearchAnswer
from apps.llm.models import CallOutcome, Origin
from apps.llm.service import TaskResult, run_task
from apps.operations.runs import recorded
from apps.ranking.questions import office_questions
from apps.sources.breaker import SourcePaused
from apps.sources.http import PoliteClient, SourceHttpError
from apps.tenancy.context import tenant_context

logger = logging.getLogger(__name__)


@shared_task(name="geo.locate_offices")
def locate_company_offices() -> None:
    with recorded("geo.locate_offices") as counts:
        http = PoliteClient()
        try:
            geocoder = get_geocoder(http)
            if geocoder is None:
                counts["not_configured"] = 1
                return
            counts.update(locate_offices(geocoder))
            counts.update(search_offices(geocoder, _asked_about()))
        finally:
            http.close()


def _asked_about() -> list[tuple[Company, str]]:
    """Each company and city that somebody's open office question is about, once.

    Read person by person, since the questions are their own rows. Only the company and the
    city leave each person's context, and the geocoder is asked after, outside any of them.
    """
    asked: list[tuple[int, str]] = []
    # The guest's postings are of placeholder companies: nothing real to look for.
    for user_id in User.objects.exclude(role=Role.DEMO).values_list("pk", flat=True):
        with tenant_context(user_id):
            questions = office_questions()
        for company_id, city in questions:
            if not any(known == company_id and names_city([named], city) for known, named in asked):
                asked.append((company_id, city))
    companies = Company.objects.in_bulk({company_id for company_id, _city in asked})
    return [(companies[company_id], city) for company_id, city in asked if company_id in companies]


@shared_task(name="geo.look_up_office", soft_time_limit=4 * 60, time_limit=5 * 60)
def look_up_office(user_id: int, lookup_id: int) -> None:
    """Look the office up on the company's site, as ``user_id`` asked and pays for (ADR 0057).

    The lookup is a shared row, written outside any person's context; the call is the person's,
    counted in their daily calls and recorded with their other calls.
    """
    lookup = (
        OfficeLookup.objects.filter(pk=lookup_id, status=LookupStatus.LOOKING)
        .select_related("company")
        .first()
    )
    if lookup is None:
        return
    result: TaskResult[SearchAnswer] = run_task(
        user_id=user_id,
        task=web_lookup.OFFICE_FINDER,
        entity=("office_lookup", lookup.pk),
        origin=Origin.ASKED,
        content=web_lookup.model_input(lookup.company.name, lookup.domain, lookup.city),
        web_search=web_lookup.web_search_for(lookup.domain),
    )
    lookup.finished_at = timezone.now()
    if result.outcome != CallOutcome.OK or result.output is None:
        # Nothing is lost: the question stays as it was, and the person may ask again.
        lookup.status = LookupStatus.NOT_EVALUATED
        lookup.outcome = str(result.outcome)[:32]
        lookup.save()
        return
    answer = result.output
    found = web_lookup.checked_address(answer, lookup.domain, lookup.city)
    lookup.pages = web_lookup.pages_found(answer, lookup.domain)
    lookup.outcome = ""
    if found is None:
        lookup.status = LookupStatus.NOTHING_FOUND
    else:
        lookup.status = LookupStatus.FOUND
        lookup.address, lookup.page, lookup.quote = found.address, found.page, found.quote
        _place(lookup)
    lookup.save()


def _place(lookup: OfficeLookup) -> None:
    """Coordinates for a found address, when a geocoder is switched on and knows it."""
    http = PoliteClient()
    try:
        geocoder = get_geocoder(http)
        if geocoder is None:
            return
        query = (
            lookup.address
            if names_city([lookup.address], lookup.city)
            else f"{lookup.address}, {lookup.city}"
        )
        try:
            point = geocoder.locate(query)
        except SourcePaused, SourceHttpError:
            # The address is offered without coordinates; the person can give them.
            logger.info("office lookup %s: the geocoder did not answer", lookup.pk)
            return
        if point is not None:
            lookup.latitude = round(point.latitude, 6)
            lookup.longitude = round(point.longitude, 6)
    finally:
        http.close()
