"""The transit stops held in memory, so that "the nearest stop of this mode" is not a query.

Tens of thousands of stops are a few megabytes. They are loaded once per process and again
whenever the seed changes, and bucketed on a coarse grid so that finding the nearest one looks
at a handful of cells, not at every stop. Scoring a posting therefore needs no database, which
is also what lets the commute components be tested without one.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass

from django.db.models import Max

from apps.geo.distance import Point, haversine_m
from apps.geo.models import TransitStop

# About 1.1 km north to south, a little less east to west at Toronto's latitude.
CELL_DEGREES = 0.01


@dataclass(frozen=True)
class Stop:
    name: str
    mode: str
    point: Point


class StopIndex:
    def __init__(self, stops: Iterable[Stop]) -> None:
        self._cells: dict[tuple[str, int, int], list[Stop]] = defaultdict(list)
        self.size = 0
        for stop in stops:
            self._cells[(stop.mode, *self._cell(stop.point))].append(stop)
            self.size += 1

    @staticmethod
    def _cell(point: Point) -> tuple[int, int]:
        return (
            math.floor(point.latitude / CELL_DEGREES),
            math.floor(point.longitude / CELL_DEGREES),
        )

    def nearest(
        self, point: Point, modes: Iterable[str], within_m: float
    ) -> tuple[Stop, float] | None:
        """The closest stop of any of ``modes`` within ``within_m`` in a straight line."""
        row, column = self._cell(point)
        # Enough cells to cover the radius whichever way the point sits in its own cell.
        reach = math.ceil(within_m / 700) + 1
        best: tuple[Stop, float] | None = None
        for mode in modes:
            for d_row in range(-reach, reach + 1):
                for d_column in range(-reach, reach + 1):
                    for stop in self._cells.get((mode, row + d_row, column + d_column), ()):
                        metres = haversine_m(point, stop.point)
                        if metres <= within_m and (best is None or metres < best[1]):
                            best = (stop, metres)
        return best


_loaded: tuple[object, StopIndex] | None = None


def stop_index() -> StopIndex:
    """The index of the stops in the database, rebuilt when a new seed has been written."""
    global _loaded
    version = TransitStop.objects.aggregate(latest=Max("seeded_at"))["latest"]
    if _loaded is None or _loaded[0] != version:
        stops = [
            Stop(name, mode, Point(latitude, longitude))
            for name, mode, latitude, longitude in TransitStop.objects.values_list(
                "name", "mode", "latitude", "longitude"
            )
        ]
        _loaded = (version, StopIndex(stops))
    return _loaded[1]
