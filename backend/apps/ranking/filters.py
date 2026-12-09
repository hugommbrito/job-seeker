"""The hard filters: what rules a posting out, and the record of why.

Ported from the rental monitor's `scoring/hard-filters.ts`. Three answers, as there: pass,
reject, or review. A filter rejects only on a fact that is known, and says which; a fact it
needed and could not find is a review, never a rejection (project rule 2). Nothing is dropped
in silence, which is also what shows, in the first week, which filter is strangling the feed.

Pure: facts and settings in, a decision out. It runs once on what the source and the rules
give, and again after extraction, when more is known.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from apps.geo.distance import Point, haversine_m
from apps.profiles.settings import HardFilters, TrackFilters
from apps.ranking.facts import PERIODS_PER_YEAR, PostingFacts


@dataclass
class FilterResult:
    # Machine-readable, each with the values that decided it.
    rejections: list[dict[str, Any]] = field(default_factory=list)
    # Facts a filter needed and did not have.
    reviews: list[dict[str, str]] = field(default_factory=list)

    @property
    def decision(self) -> str:
        if self.rejections:
            return "reject"
        return "review" if self.reviews else "pass"


_NOT_WORD = re.compile(r"[^a-z0-9]+")


def _words(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return " " + " ".join(word for word in _NOT_WORD.split(plain) if word) + " "


def effective(hard: HardFilters, overrides: TrackFilters | None) -> HardFilters:
    """The profile's filters with a track's own laid over them, where the track sets any."""
    if overrides is None:
        return hard
    changed = {name: value for name, value in overrides.model_dump().items() if value is not None}
    return hard.model_copy(update=changed)


def apply(facts: PostingFacts, hard: HardFilters, home: Point | None = None) -> FilterResult:
    result = FilterResult()

    # --- where the work is done
    if hard.workplace_types and facts.workplace_type != "unknown":
        if facts.workplace_type not in hard.workplace_types:
            result.rejections.append({"reason": "workplace_type", "posting": facts.workplace_type})
    elif hard.workplace_types:
        result.reviews.append({"field": "workplace_type", "reason": "not stated"})

    # --- the place. A remote posting is not held to a place; the rest are, when they name one.
    if hard.locations and facts.workplace_type != "remote":
        if not facts.places:
            result.reviews.append({"field": "location", "reason": "not stated"})
        else:
            wanted = [_words(place) for place in hard.locations]
            named = [_words(place) for place in facts.places]
            if not any(want in place for want in wanted for place in named):
                result.rejections.append({"reason": "location", "posting": facts.places[:3]})

    # --- pay. Only the top of the range can rule a posting out, and only in the same currency.
    floor = hard.salary_floor
    if floor is not None:
        yearly = facts.salary.yearly() if facts.salary is not None else None
        if facts.salary is None or yearly is None:
            result.reviews.append({"field": "salary", "reason": "not stated"})
        elif facts.salary.currency != floor.currency:
            result.reviews.append({"field": "salary", "reason": "another or no currency"})
        else:
            top = yearly[1] if yearly[1] is not None else yearly[0]
            floor_yearly = Decimal(floor.amount) * PERIODS_PER_YEAR[floor.period]
            if top is not None and top < floor_yearly:
                result.rejections.append(
                    {
                        "reason": "salary_floor",
                        "posting_top": str(top.quantize(Decimal(1))),
                        "floor": str(floor_yearly.quantize(Decimal(1))),
                        "origin": facts.salary.origin,
                    }
                )

    # --- level, as the title names it
    if hard.seniority:
        if facts.seniority is None:
            result.reviews.append({"field": "seniority", "reason": "the title names no level"})
        elif facts.seniority not in hard.seniority:
            result.rejections.append({"reason": "seniority", "posting": facts.seniority})

    # --- kind of employment
    if hard.employment_types and facts.employment_type != "unknown":
        if facts.employment_type not in hard.employment_types:
            result.rejections.append(
                {"reason": "employment_type", "posting": facts.employment_type}
            )
    elif hard.employment_types:
        result.reviews.append({"field": "employment_type", "reason": "not stated"})

    # --- a limit on experience, as the posting states it. Rare, so a posting that states none is
    # no question for the person: nothing is asked, and nothing is ruled out.
    cap, yours = facts.years_max, hard.experience_years
    if cap is not None and yours is not None and yours > cap:
        result.rejections.append({"reason": "experience_cap", "cap": cap, "yours": yours})

    # --- the commute's length. Needs a home and an office that is known for certain.
    if hard.max_commute_km is not None and facts.workplace_type != "remote":
        if home is None or facts.office is None:
            result.reviews.append({"field": "commute", "reason": "home or office not known"})
        else:
            km = haversine_m(home, facts.office) / 1000
            if km > hard.max_commute_km:
                result.rejections.append(
                    {"reason": "commute", "km": round(km, 1), "cap": hard.max_commute_km}
                )
    return result
