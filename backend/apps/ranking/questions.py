"""The questions a person is asked about their postings, and which of them are still open.

Shared by the review queue (apps.ranking.api) and the worker's search for offices by name
(apps.geo.tasks), so that both agree on when an office question has been answered.
"""

from __future__ import annotations

from django.conf import settings
from django.db.models import QuerySet

from apps.geo.offices import cities_named, names_city, office_in, unlocated_office_in
from apps.postings.models import JobPosting
from apps.ranking.judging import OFFICE_UNKNOWN
from apps.ranking.models import NeedsReview


def open_reviews() -> QuerySet[NeedsReview]:
    """In a tenant context: the person's questions not yet answered, of postings still open."""
    return NeedsReview.objects.filter(
        resolved_at__isnull=True, posting__closed_at__isnull=True
    ).select_related("posting", "posting__company")


def places_of(posting: JobPosting) -> list[str]:
    return [place for place in (posting.location_text, *posting.locations, posting.city) if place]


def city_of(posting: JobPosting) -> str:
    cities = cities_named(places_of(posting))
    return cities[0] if cities else ""


def is_settled(review: NeedsReview) -> bool:
    """An office question that something else has answered since it was asked: the company
    now has its one located office there, or one waiting for the geocoder to place it."""
    company = review.posting.company
    if review.kind != OFFICE_UNKNOWN or company is None:
        return False
    places = places_of(review.posting)
    if office_in(company, places) is not None:
        return True
    waiting = unlocated_office_in(company, places)
    return bool(settings.GEOCODER) and waiting is not None and waiting.geocode_source == ""


def office_questions() -> list[tuple[int, str]]:
    """In a tenant context: the company and city of each open office question, once each,
    the longest waiting first."""
    asked: list[tuple[int, str]] = []
    for review in open_reviews().filter(kind=OFFICE_UNKNOWN).order_by("created_at", "id"):
        company_id = review.posting.company_id
        city = city_of(review.posting)
        if company_id is None or not city or is_settled(review):
            continue
        if not any(known == company_id and names_city([named], city) for known, named in asked):
            asked.append((company_id, city))
    return asked
