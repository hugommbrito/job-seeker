"""Scheduled work on the map data."""

from __future__ import annotations

from celery import shared_task

from apps.accounts.models import Role, User
from apps.companies.models import Company
from apps.geo.geocoding import get_geocoder
from apps.geo.offices import locate_offices, names_city, search_offices
from apps.operations.runs import recorded
from apps.ranking.questions import office_questions
from apps.sources.http import PoliteClient
from apps.tenancy.context import tenant_context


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
