"""Scheduled work on the map data."""

from __future__ import annotations

from celery import shared_task

from apps.geo.geocoding import get_geocoder
from apps.geo.offices import locate_offices
from apps.operations.runs import recorded
from apps.sources.http import PoliteClient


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
        finally:
            http.close()
