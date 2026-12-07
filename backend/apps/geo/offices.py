"""Which office a posting's commute is measured to, and placing offices that have an address.

An office is used only when it is known to be the right one: the company's office in the
posting's own city. A posting in another city is not measured to the head office, and a
company with two offices in one city is not guessed between. Unknown is an answer here; it
gets a neutral credit and a place in the review queue, where the person can add the office.

For a question in that queue, the geocoder is also asked for the company by its name in the
city. A place it finds is kept as a suggestion for the person, never as the office (ADR 0055).
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from typing import Any

from apps.companies.models import Company, CompanyOffice, OfficeSearch
from apps.geo.distance import Point
from apps.geo.geocoding import Geocoder, Place
from apps.sources.breaker import SourcePaused
from apps.sources.http import SourceHttpError

# Offices asked about in one run: a request every two seconds or so.
OFFICES_PER_RUN = 20
# Companies searched for by name in one run, after the offices above.
SEARCHES_PER_RUN = 10
NOT_FOUND = "not_found"

_NOT_WORD = re.compile(r"[^a-z0-9]+")
# Words a company's legal name ends with that the sign on its door usually leaves out.
_LEGAL_SUFFIXES = frozenset(
    {"inc", "incorporated", "ltd", "limited", "llc", "corp", "corporation", "co", "plc", "gmbh"}
)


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


def contains_words(text: str, part: str) -> bool:
    """Whether ``part`` is in ``text`` word for word, whatever the case, accents, punctuation
    and spacing: "100 King St. W." is in "Our office: 100 King St W, Toronto"."""
    wanted = _words(part)
    return wanted.strip() != "" and wanted in _words(text)


def names_city(places: Iterable[str], city: str) -> bool:
    """Whether one of the places names this city, word for word."""
    return any(contains_words(place, city) for place in places if place)


def cities_named(places: Iterable[str]) -> list[str]:
    """The cities the places name, read as the part before the first comma ("Toronto, ON")."""
    cities = [place.split(",")[0].strip() for place in places if place]
    return list(dict.fromkeys(city for city in cities if city))


def unlocated_office_in(company: Company, places: Iterable[str]) -> CompanyOffice | None:
    """An office of the company, in a city the places name, that has no coordinates yet."""
    named = list(places)
    for office in company.offices.all():
        if office.latitude is None and office.city and names_city(named, office.city):
            return office
    return None


def office_from_address(
    company: Company, address: str, places: Iterable[str]
) -> CompanyOffice | None:
    """Record an address a posting of the company quotes, as its office in the posting's city.

    Only when the address itself names a city the posting names, and the company has no office
    there yet: an address quoted for a head office in another city is not this one. The office
    has no coordinates; the geocoder, when one is switched on, places it like any other.
    """
    named = list(places)
    for city in cities_named(named):
        if not names_city([address], city):
            continue
        # Read afresh, not from a prefetch: a sibling posting may have recorded it this run.
        known = CompanyOffice.objects.filter(company=company).exclude(city="")
        if any(names_city(named, office.city) for office in known):
            return None
        return CompanyOffice.objects.create(company=company, address=address[:300], city=city)
    return None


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


def _trade_name(name: str) -> str:
    """The company's name without its legal suffix, as plain words between spaces."""
    words = _words(name).split()
    while len(words) > 1 and words[-1] in _LEGAL_SUFFIXES:
        words.pop()
    return " " + " ".join(words) + " "


def company_place(places: Iterable[Place], company_name: str, city: str) -> Place | None:
    """The first place whose name begins with the company's and that is in the city.

    "Example Corp" matches a place called "Example" or "Example Canada", and not "Cafe Example":
    a name that only contains the company's is another business. Even a match may be a namesake,
    which is why a person confirms it.
    """
    wanted = _trade_name(company_name)
    if not wanted.strip():
        return None
    for place in places:
        if _words(place.name).startswith(wanted) and names_city([place.where], city):
            return place
    return None


def office_search_for(company: Company, city: str) -> OfficeSearch | None:
    """The search already made for the company in this city, whatever it found."""
    for search in company.office_searches.all():
        if names_city([search.city], city):
            return search
    return None


def search_offices(geocoder: Geocoder, wanted: Iterable[tuple[Company, str]]) -> dict[str, int]:
    """Ask the geocoder for each company by name in a city, once, and keep what it answered."""
    # Named apart from locate_offices' counts, which the same run records beside these.
    counts = {"suggested": 0, "nothing_suggested": 0, "search_failed": 0}
    asked = 0
    for company, city in wanted:
        if asked >= SEARCHES_PER_RUN:
            break
        if office_search_for(company, city) is not None:
            continue
        asked += 1
        try:
            places = geocoder.places(f"{company.name}, {city}")
        except SourcePaused:
            break
        except SourceHttpError:
            # Asked again next run; the breaker stops the asking if it keeps failing.
            counts["search_failed"] += 1
            continue
        place = company_place(places, company.name, city)
        found: dict[str, Any] = {}
        if place is not None:
            found = {
                "name": place.name,
                "address": place.address,
                "latitude": round(place.point.latitude, 6),
                "longitude": round(place.point.longitude, 6),
                "reference": place.reference,
            }
        # Kept either way, so that the same company and city are not asked about again.
        OfficeSearch.objects.get_or_create(
            company=company, city=city, defaults={"source": geocoder.name, **found}
        )
        counts["suggested" if place is not None else "nothing_suggested"] += 1
    return counts
