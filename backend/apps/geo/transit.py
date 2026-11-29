"""Seeding the transit stops from OpenStreetMap, through the Overpass API.

Ported from the rental monitor's `seed/transit.ts`, and extended on purpose: that project left
streetcar and bus stops out, because for a home they would have put "a transit stop" beside
nearly every address. Here the modes are kept apart and worth different amounts, so all four
are wanted.

The guard is the part to keep. A thinned-out answer and "nothing changed" look the same from
outside, so a seed that lost a line or most of a mode is refused whole, and the stops already
in the database stay.

Data from OpenStreetMap is © OpenStreetMap contributors, under the Open Database License.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from django.db import transaction

from apps.geo.distance import Point, haversine_m
from apps.geo.models import TransitMode, TransitStop

OVERPASS_URL = "https://overpass-api.de/api/interpreter"
# The query carries its own limit of 180 seconds; the client has to outlast it.
QUERY_TIMEOUT_SECONDS = 200.0
# Greater Toronto, from Burlington to Oshawa and north past Newmarket: south, west, north, east.
# Wide enough that a stop's absence is a true statement about an address, not a hole in the map.
BBOX = "43.35,-80.00,44.10,-78.80"

QUERIES: dict[str, str] = {
    # Station nodes carry the coordinates of subway and light-rail stops.
    "stations": f"""[out:json][timeout:180];
(
  node["railway"="station"]["station"="subway"]({BBOX});
  node["railway"="station"]["station"="light_rail"]({BBOX});
);
out body;""",
    # Route relations say which line calls where, through their stop members.
    "routes": f"""[out:json][timeout:180];
rel["type"="route"]["route"~"^(subway|light_rail)$"]({BBOX});
out body;
node(r);
out body;""",
    "streetcar": f"""[out:json][timeout:180];
node["railway"="tram_stop"]({BBOX});
out body;""",
    "bus": f"""[out:json][timeout:180];
node["highway"="bus_stop"]({BBOX});
out body;""",
}

# How far a line's platform may be from the station node and still be the same stop. A name
# alone is not enough: two networks in one box can each have a "Queen".
SAME_STATION_M = 1000

# What a sound seed has at least. The lines are the ones a commute in Toronto turns on; a seed
# that lost one of them is worse than no seed. The counts sit well under the real ones, so they
# trip on a truncated answer and not on a station closed for repairs.
REQUIRED_LINE_STOPS = {"1": 30, "2": 25, "4": 4, "5": 15, "6": 12}
REQUIRED_MODE_STOPS = {
    TransitMode.SUBWAY: 60,
    TransitMode.LIGHT_RAIL: 20,
    TransitMode.STREETCAR: 300,
    TransitMode.BUS: 5000,
}


class SeedRefused(Exception):
    """The answer looks thinned out. Nothing was written."""


@dataclass(frozen=True)
class SeedStop:
    osm_id: int
    name: str
    mode: str
    latitude: float
    longitude: float
    lines: tuple[str, ...] = field(default=())


def _name_key(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", re.sub(r"\s+station$", "", name.lower()))


def _nodes(payload: Any) -> list[dict[str, Any]]:
    elements = payload.get("elements") if isinstance(payload, dict) else None
    if not isinstance(elements, list):
        raise SeedRefused("an answer had no elements list")
    return [element for element in elements if isinstance(element, dict)]


def _located(element: dict[str, Any]) -> tuple[float, float] | None:
    lat, lon = element.get("lat"), element.get("lon")
    if isinstance(lat, (int, float)) and isinstance(lon, (int, float)):
        return float(lat), float(lon)
    return None


def _lines_by_name(routes: Any) -> dict[str, list[tuple[str, Point]]]:
    """Each line's stops, by name and with their place, from the route relations."""
    elements = _nodes(routes)
    members = {element["id"]: element for element in elements if element.get("type") == "node"}
    found: dict[str, list[tuple[str, Point]]] = {}
    for relation in elements:
        tags = relation.get("tags") or {}
        ref = str(tags.get("ref") or "").strip()
        if relation.get("type") != "relation" or not ref:
            continue
        for member in relation.get("members") or []:
            node = members.get(member.get("ref")) if member.get("type") == "node" else None
            place = _located(node) if node else None
            name = (node.get("tags") or {}).get("name") if node else None
            if place and name:
                found.setdefault(_name_key(name), []).append((ref, Point(*place)))
    return found


def parse(answers: dict[str, Any]) -> list[SeedStop]:
    """Turn the four answers into stops, each station with the lines that call there."""
    lines = _lines_by_name(answers["routes"])
    stops: dict[int, SeedStop] = {}
    for element in _nodes(answers["stations"]):
        place = _located(element)
        tags = element.get("tags") or {}
        name = str(tags.get("name") or "")
        if element.get("type") != "node" or place is None or not name:
            continue
        here = Point(*place)
        # The same name and the same place: every real interchange, and no namesake elsewhere.
        calling = sorted(
            {
                ref
                for ref, platform in lines.get(_name_key(name), [])
                if haversine_m(here, platform) <= SAME_STATION_M
            }
        )
        mode = TransitMode.LIGHT_RAIL if tags.get("station") == "light_rail" else TransitMode.SUBWAY
        stops[int(element["id"])] = SeedStop(
            int(element["id"]), name[:200], mode, *place, tuple(calling)
        )
    for key, mode in (("streetcar", TransitMode.STREETCAR), ("bus", TransitMode.BUS)):
        for element in _nodes(answers[key]):
            place = _located(element)
            if element.get("type") != "node" or place is None:
                continue
            name = str((element.get("tags") or {}).get("name") or "")[:200]
            # A stop that is both keeps the better mode it was first given.
            stops.setdefault(int(element["id"]), SeedStop(int(element["id"]), name, mode, *place))
    return list(stops.values())


def problems(stops: list[SeedStop]) -> list[str]:
    """Why this seed should not be written; empty when it looks whole."""
    found = []
    for mode, least in REQUIRED_MODE_STOPS.items():
        count = sum(stop.mode == mode for stop in stops)
        if count < least:
            found.append(f"{mode.label}: found {count} stops, expected at least {least}")
    for line, least in REQUIRED_LINE_STOPS.items():
        count = sum(line in stop.lines for stop in stops)
        if count < least:
            found.append(f"Line {line}: found {count} stations, expected at least {least}")
    return found


def fetch(ask: Callable[[str], Any]) -> dict[str, Any]:
    """Ask the four questions, one at a time. ``ask`` takes a query and returns its answer."""
    return {name: ask(query) for name, query in QUERIES.items()}


def write(stops: list[SeedStop], now: datetime) -> dict[str, int]:
    """Replace every stop with the new seed, or raise ``SeedRefused`` and change nothing."""
    found = problems(stops)
    if found:
        raise SeedRefused(
            "The transit seed looks thinned out; nothing was written:\n  " + "\n  ".join(found)
        )
    with transaction.atomic():
        TransitStop.objects.all().delete()
        TransitStop.objects.bulk_create(
            [
                TransitStop(
                    osm_id=stop.osm_id,
                    name=stop.name,
                    mode=stop.mode,
                    lines=list(stop.lines),
                    latitude=stop.latitude,
                    longitude=stop.longitude,
                    seeded_at=now,
                )
                for stop in stops
            ],
            batch_size=2000,
        )
    return {str(mode): sum(stop.mode == mode for stop in stops) for mode in TransitMode.values}
