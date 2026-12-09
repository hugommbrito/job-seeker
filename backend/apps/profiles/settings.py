"""The parts of a profile that differ between users, as validated shapes (project rule 3).

Stored as JSON and validated here on every read. A stored value that no longer validates is
logged and replaced by the defaults for that read, so one bad row cannot break a user's pages.
Phase 2 widens these shapes for ranking; anything it adds must keep old rows valid.
"""

from __future__ import annotations

import logging
from datetime import time
from decimal import Decimal
from typing import Annotated, Literal, Self

import pydantic
from pydantic import Field, StringConstraints

logger = logging.getLogger(__name__)

Place = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=150)]

WorkplaceType = Literal["remote", "hybrid", "onsite"]
EmploymentType = Literal["full_time", "part_time", "contract", "temporary", "internship"]
Seniority = Literal[
    "intern", "junior", "intermediate", "senior", "staff", "principal", "manager", "director"
]


class Strict(pydantic.BaseModel):
    model_config = pydantic.ConfigDict(extra="forbid")


class SalaryFloor(Strict):
    amount: Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=2)]
    currency: Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")] = "CAD"
    period: Literal["year", "month", "hour"] = "year"


class HardFilters(Strict):
    """What eliminates a posting outright. An empty list means "any"; nothing is assumed."""

    workplace_types: list[WorkplaceType] = Field(default_factory=list, max_length=3)
    locations: list[Place] = Field(default_factory=list, max_length=20)
    salary_floor: SalaryFloor | None = None
    seniority: list[Seniority] = Field(default_factory=list, max_length=8)
    employment_types: list[EmploymentType] = Field(default_factory=list, max_length=5)
    max_commute_km: Annotated[float, Field(gt=0, le=200)] | None = None
    # The person's own years of experience. A posting that states a lower limit on experience
    # is ruled out; one that states none never is.
    experience_years: Annotated[float, Field(ge=0, le=60)] | None = None


class QuietHours(Strict):
    """No pushed notification between these times, in the user's timezone. May wrap midnight."""

    start: time
    end: time


class NotifySettings(Strict):
    quiet_hours: QuietHours | None = Field(
        default_factory=lambda: QuietHours(start=time(22, 0), end=time(8, 0))
    )
    # After this many days without news on an application waiting for the employer, suggest a
    # follow-up or marking it as ghosted.
    follow_up_after_days: Annotated[int, Field(ge=3, le=90)] = 14
    remind_next_action: bool = True
    remind_decision_due: bool = True
    remind_quiet: bool = True
    # Once a day, from this hour of the person's own clock: the best new postings, what is due
    # and the week's interviews. Not sent on a day with nothing to say.
    daily_digest: bool = True
    digest_hour: Annotated[int, Field(ge=0, le=23)] = 8
    # A posting judged at this score or above is announced at once, without waiting for the
    # digest. Nothing is, until the person sets a score: what counts as high is theirs to say.
    alert_min_score: Annotated[int, Field(ge=1, le=100)] | None = None


TransitMode = Literal["subway", "light_rail", "streetcar", "bus"]


class TransitTier(Strict):
    """One rung of the ladder an office's transit is judged on.

    An office gets ``credit`` when a stop of one of ``modes`` is within ``full_within_m`` on
    foot, less as the walk grows, and nothing from this rung beyond ``zero_at_m``.
    """

    modes: Annotated[list[TransitMode], Field(min_length=1, max_length=4)]
    credit: Annotated[float, Field(ge=0, le=1)]
    full_within_m: Annotated[float, Field(ge=0, le=5000)] = 400
    zero_at_m: Annotated[float, Field(gt=0, le=10000)] = 900

    @pydantic.model_validator(mode="after")
    def _decays_outward(self) -> Self:
        if self.zero_at_m <= self.full_within_m:
            raise ValueError("zero_at_m must be beyond full_within_m")
        return self


def _default_ladder() -> list[TransitTier]:
    return [
        TransitTier(modes=["subway", "light_rail"], credit=1.0),
        TransitTier(modes=["streetcar"], credit=0.6),
        TransitTier(modes=["bus"], credit=0.3),
    ]


class CommuteSettings(Strict):
    """How a person values the way to an office. Straight-line and offline by design."""

    # Full credit for an office this close to home; none from ``zero_at_km`` on.
    full_credit_km: Annotated[float, Field(ge=0, le=200)] = 5
    zero_at_km: Annotated[float, Field(gt=0, le=500)] = 30
    transit_ladder: Annotated[list[TransitTier], Field(max_length=8)] = Field(
        default_factory=_default_ladder
    )
    # Days a week on site when the posting does not say, by workplace type.
    hybrid_days: Annotated[int, Field(ge=1, le=5)] = 3
    onsite_days: Annotated[int, Field(ge=1, le=5)] = 5
    # What an office nobody could locate is worth: neither rewarded nor punished for it.
    unknown_office_credit: Annotated[float, Field(ge=0, le=1)] = 0.5

    @pydantic.model_validator(mode="after")
    def _decays_outward(self) -> Self:
        if self.zero_at_km <= self.full_credit_km:
            raise ValueError("zero_at_km must be beyond full_credit_km")
        return self


# Every component the scorer knows, by the name a profile's weights use for it. A weight under
# any other name is refused: a typo would otherwise drop a criterion without a word.
COMPONENTS = (
    "mustHaveCoverage",
    "niceToHaveCoverage",
    "seniorityFit",
    "stackOverlap",
    "domainMatch",
    "languageBonus",
    "salaryFit",
    "transparency",
    "ghostRisk",
    "commuteDistance",
    "officeTransit",
    "companyFocus",
)

Tag = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
Language = Annotated[
    str, StringConstraints(strip_whitespace=True, to_lower=True, pattern=r"^[A-Za-z]{2}$")
]
Weight = Annotated[float, Field(ge=0, le=100)]


def _default_weights() -> dict[str, float]:
    # They need not add up to anything: the score divides by the weights that were used.
    return {
        "mustHaveCoverage": 30,
        "niceToHaveCoverage": 8,
        "seniorityFit": 12,
        "stackOverlap": 10,
        "domainMatch": 6,
        "languageBonus": 4,
        "salaryFit": 10,
        "transparency": 5,
        "ghostRisk": 5,
        "commuteDistance": 6,
        "officeTransit": 4,
        **ADDED_LATER,
    }


# Components that came after people could save their weights, with the weight a stored set
# that lacks them reads as. Read as zero, a new component would be off for everyone who had
# ever pressed save, and nothing would say so.
ADDED_LATER: dict[str, float] = {"companyFocus": 10}


class SoftSettings(Strict):
    """What a person prefers, as opposed to what rules a posting out. All of it has a default,
    so a profile written before this existed reads as the defaults."""

    weights: dict[str, Weight] = Field(default_factory=_default_weights)
    commute: CommuteSettings = Field(default_factory=CommuteSettings)
    # The salary that earns full credit; credit falls in a straight line to the hard floor.
    salary_target: SalaryFloor | None = None
    # Matched against a company's tags, such as "fintech".
    preferred_domains: Annotated[list[Tag], Field(max_length=20)] = Field(default_factory=list)
    # Languages the person works in, as two-letter codes. A posting that asks for one of them
    # beyond English counts in their favour.
    languages: Annotated[list[Language], Field(max_length=10)] = Field(
        default_factory=lambda: ["en"]
    )
    # Skills beyond the ones named on the bullets of the experience bank.
    extra_skills: Annotated[list[Tag], Field(max_length=50)] = Field(default_factory=list)
    # How many postings a day are sent to be judged. Each is a model call or two.
    judged_per_day: Annotated[int, Field(ge=0, le=100)] = 20
    # The share of its score a posting keeps when the judge finds it another kind of work than
    # the track's, on words the posting holds. 1 keeps it whole; 0 sends it to the bottom.
    different_role_factor: Annotated[float, Field(ge=0, le=1)] = 0.5

    @pydantic.field_validator("weights")
    @classmethod
    def _known_components(cls, weights: dict[str, float]) -> dict[str, float]:
        unknown = sorted(set(weights) - set(COMPONENTS))
        if unknown:
            raise ValueError(
                f"unknown components: {', '.join(unknown)}. Known: {', '.join(COMPONENTS)}"
            )
        return {**ADDED_LATER, **weights}


class TrackFilters(Strict):
    """A track's own filters, replacing the profile's where set."""

    workplace_types: list[WorkplaceType] | None = None
    locations: list[Place] | None = None
    seniority: list[Seniority] | None = None


def read[ShapeT: pydantic.BaseModel](shape: type[ShapeT], stored: object, where: str) -> ShapeT:
    """Validate a stored value, falling back to the defaults (and saying so in the log)."""
    try:
        return shape.model_validate(stored or {})
    except pydantic.ValidationError:
        # The row's id only: the value itself is the user's data.
        logger.warning("%s: stored %s is invalid; using the defaults", where, shape.__name__)
        return shape()
