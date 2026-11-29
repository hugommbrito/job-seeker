"""Distances on the ground, ported from the rental monitor's `geo/distance.ts`."""

from __future__ import annotations

import math
from dataclasses import dataclass

EARTH_RADIUS_M = 6_371_008.8
# A city's street grid makes a walk roughly 30% longer than the straight line. Cheap, and good
# enough to rank stops by: a routing engine would not change which one is nearest.
WALKING_DETOUR_FACTOR = 1.3


@dataclass(frozen=True)
class Point:
    latitude: float
    longitude: float


def haversine_m(a: Point, b: Point) -> float:
    """Straight-line distance in metres. At a commute's scale the error is in metres."""
    lat1, lat2 = math.radians(a.latitude), math.radians(b.latitude)
    d_lat = lat2 - lat1
    d_lng = math.radians(b.longitude - a.longitude)
    h = math.sin(d_lat / 2) ** 2 + math.sin(d_lng / 2) ** 2 * math.cos(lat1) * math.cos(lat2)
    return 2 * EARTH_RADIUS_M * math.asin(min(1.0, math.sqrt(h)))


def walking_m(a: Point, b: Point) -> float:
    return haversine_m(a, b) * WALKING_DETOUR_FACTOR
