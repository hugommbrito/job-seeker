"""Proof, by trying, of the two things the commute components must always do.

Run by `manage.py verify` and by the tests. Offices are walked outward from a home and from a
stop of each mode, a step at a time, and the score at each step is compared with the one
before. Nothing here touches the database or the network.
"""

from __future__ import annotations

from apps.geo.commute import StraightLine, commute_distance, office_transit, scaled_by_days
from apps.geo.distance import Point
from apps.geo.index import Stop, StopIndex
from apps.profiles.settings import CommuteSettings

# A public landmark, used as "home" for the walk outward. Nobody's address.
ORIGIN = Point(43.6452, -79.3806)
# About 111 metres of latitude.
STEP_DEGREES = 0.001


def _north(steps: int) -> Point:
    return Point(ORIGIN.latitude + steps * STEP_DEGREES, ORIGIN.longitude)


def ladder_problems(settings: CommuteSettings | None = None) -> list[str]:
    """Every way the components break their promises under these settings; empty when none."""
    settings = settings or CommuteSettings()
    problems: list[str] = []
    estimator = StraightLine()

    # 1. A closer office never scores lower on distance, whatever the days on site.
    for days in (1.0, 3.0, 5.0):
        previous = 1.0
        for steps in range(0, 600, 5):
            raw = commute_distance(estimator.estimate(ORIGIN, _north(steps)), settings)
            score = scaled_by_days(raw, days)
            if score > previous + 1e-9:
                problems.append(f"commuteDistance rose with distance at step {steps}, {days} days")
                break
            previous = score

    # 2. Nor on transit: walking away from the only stop never raises the score.
    modes = ("subway", "light_rail", "streetcar", "bus")
    at_equal_distance: dict[str, list[float]] = {}
    for mode in modes:
        index = StopIndex([Stop("a stop", mode, ORIGIN)])
        previous = 1.0
        scores = []
        for steps in range(0, 40):
            score = office_transit(_north(steps), index, settings)
            scores.append(score)
            if score > previous + 1e-9:
                problems.append(f"officeTransit rose with distance from a {mode} stop")
                break
            previous = score
        at_equal_distance[mode] = scores

    # 3. At the same distance: subway and light rail, then streetcar, then bus.
    for step, (subway, rail, streetcar, bus) in enumerate(
        zip(*(at_equal_distance[mode] for mode in modes), strict=False)
    ):
        if not (min(subway, rail) >= streetcar >= bus):
            problems.append(f"the modes are out of order at {step * 111} m from the stop")
            break
    if (
        not at_equal_distance["subway"][0]
        > at_equal_distance["streetcar"][0]
        > (at_equal_distance["bus"][0])
        > 0
    ):
        problems.append("at the stop itself the modes do not rank subway, streetcar, bus")

    # 4. A stop of a better mode never lowers the score a worse one already gives.
    office = _north(6)
    alone = office_transit(office, StopIndex([Stop("bus", "bus", office)]), settings)
    both = office_transit(
        office,
        StopIndex([Stop("bus", "bus", office), Stop("far subway", "subway", _north(0))]),
        settings,
    )
    if both < alone - 1e-9:
        problems.append("a distant subway stop lowered the score a bus stop at the door gave")
    return problems
