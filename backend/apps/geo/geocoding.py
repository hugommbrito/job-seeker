"""Finding where an office's address is, behind an interface, and off unless configured.

Only ever asked about offices, which are public business addresses. Where a person lives is
never sent to a geocoder: it is set on a map or typed (ADR 0020).

A result is kept only when it is a place on a street. A geocoder that does not know an address
answers with the middle of its city, and an office placed there would make every posting in
that city look equally close: so a city, a postcode or a region is "not found".

A geocoder can also be asked for a company by its name in a city. What it finds there is a
named place, which may be another business with the same name: it is offered to a person to
confirm, never placed as the office on its own (ADR 0055).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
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
# What a place on OpenStreetMap is called by: its kind and number, as in its own address.
_REFERENCE = re.compile(r"^(node|way|relation)/[0-9]{1,20}$")
_PLACES_PER_SEARCH = 5


@dataclass(frozen=True)
class Place:
    """A named place on a street, as a geocoder describes it."""

    name: str
    # The street address, as a person would write it on a form.
    address: str
    # Every part of the place's address on one line, for telling which city it is in.
    where: str
    point: Point
    # The place on OpenStreetMap, such as "node/123"; empty when it was not given.
    reference: str


class Geocoder(Protocol):
    name: str

    def locate(self, address: str) -> Point | None:
        """The address's coordinates, or None when it is not known to street level."""
        ...

    def places(self, query: str) -> list[Place]:
        """Named places on a street that the query finds, best first."""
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
        results = self._search(address, limit=1)
        return _street_level(results[0]) if results else None

    def places(self, query: str) -> list[Place]:
        found = (_place(result) for result in self._search(query, limit=_PLACES_PER_SEARCH))
        return [place for place in found if place is not None]

    def _search(self, query: str, limit: int) -> list[dict[str, Any]]:
        params = {"q": query, "format": "jsonv2", "limit": str(limit), "addressdetails": "1"}
        if settings.GEOCODER_COUNTRY_CODES:
            params["countrycodes"] = settings.GEOCODER_COUNTRY_CODES
        results = Breaker(Source.NOMINATIM, min_interval=self.min_interval, jitter=self.jitter).run(
            lambda: self._http.get_json(NOMINATIM_URL, params)
        )
        if not isinstance(results, list):
            return []
        return [result for result in results if isinstance(result, dict)]


def _street_level(result: dict[str, Any]) -> Point | None:
    parts = result.get("address")
    numbered = isinstance(parts, dict) and bool(parts.get("house_number"))
    if not numbered and result.get("category") not in _STREET_LEVEL_CATEGORIES:
        return None
    try:
        return Point(float(result["lat"]), float(result["lon"]))
    except KeyError, TypeError, ValueError:
        return None


def _place(result: dict[str, Any]) -> Place | None:
    """A named place on a street, or None for an area, a nameless point or a malformed answer."""
    point = _street_level(result)
    name = result.get("name")
    if point is None or not isinstance(name, str) or not name.strip():
        return None
    raw_parts = result.get("address")
    parts = {
        key: value.strip()
        for key, value in (raw_parts.items() if isinstance(raw_parts, dict) else ())
        if isinstance(value, str) and value.strip()
    }
    street = " ".join(parts[key] for key in ("house_number", "road") if key in parts)
    raw_display = result.get("display_name")
    display = raw_display if isinstance(raw_display, str) else ""
    reference = f"{result.get('osm_type')}/{result.get('osm_id')}"
    return Place(
        name=name.strip()[:300],
        address=(street or display)[:300],
        where=", ".join(parts.values()) or display,
        point=point,
        reference=reference if _REFERENCE.match(reference) else "",
    )


def get_geocoder(http: PoliteClient) -> Geocoder | None:
    """The configured geocoder, or None: with none, offices are placed by hand in the admin."""
    if settings.GEOCODER == "nominatim":
        return Nominatim(http)
    return None
