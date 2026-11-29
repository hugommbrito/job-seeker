"""The two commute components: how far the office is from home, and what serves the office.

An offline heuristic, computed here from straight lines and never sent to a model or to a
routing service: where somebody lives does not leave the server (decision 25 in the planning
log). `CommuteEstimator` is the seam where a routing service could be put later without
touching the scorer.

Every function is pure: points and settings in, a number in [0, 1] out. That is what lets
`manage.py verify` prove the two properties the plan asks for, that a closer office never
scores lower and that subway, streetcar and bus rank in that order at the same distance.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from apps.geo.distance import WALKING_DETOUR_FACTOR, Point, haversine_m
from apps.geo.index import StopIndex
from apps.profiles.settings import CommuteSettings, TransitTier


def linear_decay(value: float, full_until: float, zero_at: float) -> float:
    """1 up to ``full_until``, 0 from ``zero_at``, and a straight line in between."""
    if value <= full_until:
        return 1.0
    if value >= zero_at:
        return 0.0
    return (zero_at - value) / (zero_at - full_until)


@dataclass(frozen=True)
class CommuteEstimate:
    distance_km: float


class CommuteEstimator(Protocol):
    def estimate(self, home: Point, office: Point) -> CommuteEstimate: ...


class StraightLine:
    """The estimator in use: the distance as the crow flies."""

    def estimate(self, home: Point, office: Point) -> CommuteEstimate:
        return CommuteEstimate(distance_km=haversine_m(home, office) / 1000)


def commute_distance(estimate: CommuteEstimate, settings: CommuteSettings) -> float:
    return linear_decay(estimate.distance_km, settings.full_credit_km, settings.zero_at_km)


def _tier_credit(tier: TransitTier, office: Point, stops: StopIndex) -> float:
    # The ladder is in walking metres; the index searches in straight ones.
    found = stops.nearest(office, tier.modes, tier.zero_at_m / WALKING_DETOUR_FACTOR)
    if found is None:
        return 0.0
    walk = found[1] * WALKING_DETOUR_FACTOR
    return tier.credit * linear_decay(walk, tier.full_within_m, tier.zero_at_m)


def office_transit(office: Point, stops: StopIndex, settings: CommuteSettings) -> float:
    """The best any rung of the ladder gives this office.

    The best, not the first that has a stop in range: a subway station at the very edge of its
    range would otherwise score an office lower than the streetcar stop at its door.
    """
    return max((_tier_credit(tier, office, stops) for tier in settings.transit_ladder), default=0.0)


def days_on_site(workplace_type: str, stated: float | None, settings: CommuteSettings) -> float:
    """Days a week in the office: what the posting states, or the profile's usual number."""
    if workplace_type == "remote":
        return 0.0
    if stated is not None:
        return min(5.0, max(0.0, stated))
    return float(settings.hybrid_days if workplace_type == "hybrid" else settings.onsite_days)


def scaled_by_days(raw: float, days: float) -> float:
    """A commute made two days a week costs two fifths of one made every day."""
    return 1 - (1 - raw) * days / 5
