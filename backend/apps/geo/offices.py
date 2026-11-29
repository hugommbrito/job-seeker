"""Which office a posting's commute is measured to, and placing offices that have an address.

An office is used only when it is known to be the right one: the company's office in the
posting's own city. A posting in another city is not measured to the head office, and a
company with two offices in one city is not guessed between. Unknown is an answer here; it
gets a neutral credit and a place in the review queue, where the person can add the office.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable

from apps.companies.models import Company, CompanyOffice
from apps.geo.distance import Point
from apps.geo.geocoding import Geocoder
from apps.sources.breaker import SourcePaused
from apps.sources.http import SourceHttpError

# Offices asked about in one run: a request every two seconds or so.
OFFICES_PER_RUN = 20
NOT_FOUND = "not_found"

_NOT_WORD = re.compile(r"[^a-z0-9]+")


def _words(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return " " + " ".join(word for word in _NOT_WORD.split(plain) if word) + " "


def office_in(company: Company, places: Iterable[str]) -> CompanyOffice | None:
    """The company's one located office in a city that the posting's places name."""
    named = [_words(place) for place in places if place]
    matches = [
        office
        for office in company.offices.all()
        if office.latitude is not None
        and office.city
        and any(_words(office.city) in place for place in named)
    ]
    return matches[0] if len(matches) == 1 else None


def point_of(office: CompanyOffice) -> Point | None:
    if office.latitude is None or office.longitude is None:
        return None
    return Point(float(office.latitude), float(office.longitude))


def locate_offices(geocoder: Geocoder) -> dict[str, int]:
    """Ask the geocoder about offices that have an address and no coordinates yet."""
    counts = {"located": 0, "not_found": 0, "failed": 0}
    waiting = CompanyOffice.objects.filter(latitude__isnull=True, geocode_source="").exclude(
        address=""
    )
    for office in waiting.order_by("id")[:OFFICES_PER_RUN]:
        try:
            point = geocoder.locate(office.address)
        except SourcePaused:
            break
        except SourceHttpError:
            # Asked again next run; the breaker stops the asking if it keeps failing.
            counts["failed"] += 1
            continue
        if point is None:
            # Recorded, so that the same address is not asked about for ever. The owner places
            # it by hand in the admin, or corrects the address and clears this mark.
            office.geocode_source = NOT_FOUND
            counts["not_found"] += 1
        else:
            office.latitude = round(point.latitude, 6)
            office.longitude = round(point.longitude, 6)
            office.geocode_source = geocoder.name
            counts["located"] += 1
        office.save(update_fields=["latitude", "longitude", "geocode_source"])
    return counts
