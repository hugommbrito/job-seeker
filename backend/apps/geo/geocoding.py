"""Finding where an office's address is, behind an interface, and off unless configured.

Only ever asked about offices, which are public business addresses. Where a person lives is
never sent to a geocoder: it is set on a map or typed (ADR 0020).

A result is kept only when it is a place on a street. A geocoder that does not know an address
answers with the middle of its city, and an office placed there would make every posting in
that city look equally close: so a city, a postcode or a region is "not found".
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any, Protocol

from django.conf import settings

from apps.geo.distance import Point
from apps.sources.breaker import Breaker
from apps.sources.http import PoliteClient
from apps.sources.models import Source

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
# What Nominatim calls a result that is a building or a business, not an area.
_STREET_LEVEL_CATEGORIES = frozenset({"building", "office", "amenity", "shop", "craft", "tourism"})


class Geocoder(Protocol):
    name: str

    def locate(self, address: str) -> Point | None:
        """The address's coordinates, or None when it is not known to street level."""
        ...


class Nominatim:
    """OpenStreetMap's public geocoder. Its policy allows one request a second at most, asks
    for a User-Agent that names the app, and asks that answers be kept, not asked for again:
    each office is asked about once, and the answer is stored on the office."""

    name = "nominatim"
    min_interval = timedelta(seconds=2)
    jitter = timedelta(seconds=1)

    def __init__(self, http: PoliteClient) -> None:
        self._http = http

    def locate(self, address: str) -> Point | None:
        params = {"q": address, "format": "jsonv2", "limit": "1", "addressdetails": "1"}
        if settings.GEOCODER_COUNTRY_CODES:
            params["countrycodes"] = settings.GEOCODER_COUNTRY_CODES
        results = Breaker(Source.NOMINATIM, min_interval=self.min_interval, jitter=self.jitter).run(
            lambda: self._http.get_json(NOMINATIM_URL, params)
        )
        if not isinstance(results, list) or not results or not isinstance(results[0], dict):
            return None
        return _street_level(results[0])


def _street_level(result: dict[str, Any]) -> Point | None:
    parts = result.get("address")
    numbered = isinstance(parts, dict) and bool(parts.get("house_number"))
    if not numbered and result.get("category") not in _STREET_LEVEL_CATEGORIES:
        return None
    try:
        return Point(float(result["lat"]), float(result["lon"]))
    except KeyError, TypeError, ValueError:
        return None


def get_geocoder(http: PoliteClient) -> Geocoder | None:
    """The configured geocoder, or None: with none, offices are placed by hand in the admin."""
    if settings.GEOCODER == "nominatim":
        return Nominatim(http)
    return None
