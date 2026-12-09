"""The score: twelve components, each a number between 0 and 1 or nothing, and their weighted
sum. Computed here, in code, from the profile's weights. The model never produces a score
(project rule 4): it gives verdicts, and this turns them into a number that can be explained.

Ported from the rental monitor's `scoring/scorer.ts` and `scoring/components`:

    score = sum(value x weight) / sum(weights of the components that had a value) x 100

A component with nothing to go on returns nothing and leaves both sums, so a posting is scored
on what is known and not punished for a gap. The exception is a gap that would otherwise be a
reward: an office nobody could locate gets the profile's neutral credit, not a free pass.

One verdict is not a component: the kind of work. A job the judge found to be another kind of
work than the track's keeps only the profile's share of its score, and its seniority is left
out, since a level in another line of work says nothing of fit (ADR 0067). What that takes off
is in the breakdown as a negative line, so the breakdown still adds up to the score.

Everything here is deterministic and makes no call anywhere: the same stored verdicts and the
same weights give the same score to the last digit, which is what lets `manage.py rank_stored`
recompute every score when a weight changes.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any

from apps.geo.commute import (
    StraightLine,
    commute_distance,
    days_on_site,
    linear_decay,
    office_transit,
    scaled_by_days,
)
from apps.geo.distance import Point
from apps.geo.index import StopIndex
from apps.profiles.settings import COMPONENTS, HardFilters, SoftSettings
from apps.ranking.facts import PERIODS_PER_YEAR, PostingFacts

# Ontario's posting rules: a published range may be no wider than this, in dollars a year,
# unless the job pays more than the exemption. Legal facts about the jurisdiction.
LEGAL_RANGE_WIDTH = Decimal(50_000)
LEGAL_RANGE_EXEMPT_ABOVE = Decimal(200_000)
# A posting this many days old is as likely to be live as a new one; past the second, not.
FRESH_FOR_DAYS, STALE_AT_DAYS = 30, 120

VERDICT_CREDIT = {"met": 1.0, "partial": 0.5, "missing": 0.0}
SENIORITY_CREDIT = {"match": 1.0, "below": 0.5, "above": 0.25}
# The breakdown's line for what a different kind of work took off the score. Not a component:
# it has no weight, and a profile cannot name it.
DIFFERENT_ROLE = "differentRole"


class UnknownComponent(ValueError):
    """A weight names a component the scorer does not have. Never ignored."""


@dataclass
class Context:
    """Everything a component may look at. Assembled by the caller; read-only here."""

    facts: PostingFacts
    soft: SoftSettings
    hard: HardFilters
    now: datetime
    # When the posting was published, or first seen when the source does not say.
    posted_at: datetime
    # Other postings of the same company with the very same text: how often it was reposted.
    reposts: int = 0
    company_tags: list[str] = field(default_factory=list)
    # The stored reading of the posting and the stored verdicts, when there are any.
    extraction: dict[str, Any] | None = None
    verdicts: dict[str, Any] | None = None
    # The person's skills, lower-cased: the bank's and the extra ones.
    skills: frozenset[str] = frozenset()
    home: Point | None = None
    stops: StopIndex | None = None
    ai_screening: str = "unknown"
    existing_vacancy: str = "unknown"
    # How closely the person follows the posting's company: more, normal or less.
    focus: str = "normal"


def _coverage(context: Context, importance: str) -> float | None:
    if context.verdicts is None or context.extraction is None:
        return None
    wanted = {
        requirement["id"]
        for requirement in context.extraction["requirements"]
        if requirement["importance"] == importance
    }
    credits = [
        VERDICT_CREDIT[verdict["verdict"]]
        for verdict in context.verdicts["requirements"]
        # Unknown is skipped: neither met nor missing.
        if verdict["requirement_id"] in wanted and verdict["verdict"] in VERDICT_CREDIT
    ]
    return sum(credits) / len(credits) if credits else None


def must_have_coverage(context: Context) -> float | None:
    return _coverage(context, "must")


def nice_to_have_coverage(context: Context) -> float | None:
    return _coverage(context, "nice")


def different_role(context: Context) -> bool:
    """The judge found the job to be another kind of work, on words the posting holds."""
    return (context.verdicts or {}).get("role") == "different"


def seniority_fit(context: Context) -> float | None:
    if context.verdicts is None or different_role(context):
        return None
    return SENIORITY_CREDIT.get(context.verdicts.get("seniority", "unknown"))


def stack_overlap(context: Context) -> float | None:
    stack = [item.lower() for item in (context.extraction or {}).get("stack", [])]
    if not stack:
        return None
    return sum(item in context.skills for item in stack) / len(stack)


def domain_match(context: Context) -> float | None:
    preferred = {domain.lower() for domain in context.soft.preferred_domains}
    tags = {tag.lower() for tag in context.company_tags}
    if not preferred or not tags:
        return None
    return 1.0 if preferred & tags else 0.0


def language_bonus(context: Context) -> float | None:
    asked = set((context.extraction or {}).get("languages", [])) - {"en"}
    # Only French can be matched by name; "other" says a language is asked without saying which.
    if "fr" not in asked:
        return None
    return 1.0 if "fr" in context.soft.languages else 0.0


def _yearly_pay(context: Context) -> tuple[Decimal | None, Decimal | None, str] | None:
    salary = context.facts.salary
    yearly = salary.yearly() if salary is not None else None
    if salary is None or yearly is None or (yearly[0] is None and yearly[1] is None):
        return None
    return yearly[0], yearly[1], salary.currency


def salary_fit(context: Context) -> float | None:
    target, pay = context.soft.salary_target, _yearly_pay(context)
    if target is None or pay is None or pay[2] != target.currency:
        return None
    low, high, _currency = pay
    known = [amount for amount in (low, high) if amount is not None]
    middle = sum(known, Decimal(0)) / len(known)
    target_yearly = Decimal(target.amount) * PERIODS_PER_YEAR[target.period]
    floor = context.hard.salary_floor
    floor_yearly = (
        Decimal(floor.amount) * PERIODS_PER_YEAR[floor.period]
        if floor is not None and floor.currency == target.currency
        else Decimal(0)
    )
    if target_yearly <= floor_yearly:
        return 1.0 if middle >= target_yearly else 0.0
    # Full credit at the target or above, none at the floor, a straight line between: the
    # credit decays with how far the pay falls short of the target.
    shortfall = float(target_yearly - middle)
    return linear_decay(shortfall, 0.0, float(target_yearly - floor_yearly))


def transparency(context: Context) -> float | None:
    """What the posting discloses, of the four things Ontario's rules ask a posting to say."""
    pay = _yearly_pay(context)
    width_ok = False
    if pay is not None and pay[0] is not None and pay[1] is not None:
        width_ok = pay[1] - pay[0] <= LEGAL_RANGE_WIDTH or pay[1] > LEGAL_RANGE_EXEMPT_ABOVE
    disclosed = [
        pay is not None,
        width_ok,
        context.ai_screening in ("yes", "no"),
        context.existing_vacancy in ("yes", "no"),
    ]
    return sum(disclosed) / len(disclosed)


def ghost_risk(context: Context) -> float | None:
    """High when the posting looks live: recent, and not the same text posted again and again."""
    # In whole days, so that the same day's two computations agree to the last digit.
    age_days = float(max(0, (context.now.date() - context.posted_at.date()).days))
    fresh = linear_decay(age_days, FRESH_FOR_DAYS, STALE_AT_DAYS)
    not_reposted = {0: 1.0, 1: 0.5}.get(context.reposts, 0.0)
    return (fresh + not_reposted) / 2


def _commute(context: Context, raw: Callable[[Point], float | None]) -> float | None:
    facts, commute = context.facts, context.soft.commute
    if facts.workplace_type == "remote":
        # No commute, so nothing to score: left out of the average, not given full credit.
        # Full credit put every remote posting ahead of every local one by the commute's
        # weight, though a remote role draws more applicants, not fewer (ADR 0051).
        return None
    if facts.office is None:
        # Not known is not the same as near. The review queue asks the person for the office.
        return commute.unknown_office_credit
    value = raw(facts.office)
    if value is None:
        return None
    return scaled_by_days(value, days_on_site(facts.workplace_type, facts.days_on_site, commute))


def commute_distance_component(context: Context) -> float | None:
    home = context.home

    def raw(office: Point) -> float | None:
        if home is None:
            return None
        return commute_distance(StraightLine().estimate(home, office), context.soft.commute)

    return _commute(context, raw)


def office_transit_component(context: Context) -> float | None:
    stops = context.stops

    def raw(office: Point) -> float | None:
        if stops is None or stops.size == 0:
            # No stops seeded is no data about any office, not "no transit near this one".
            return None
        return office_transit(office, stops, context.soft.commute)

    return _commute(context, raw)


def company_focus(context: Context) -> float | None:
    """The person's own lean toward the company. Normal is no lean: nothing, not a half."""
    return {"more": 1.0, "less": 0.0}.get(context.focus)


SCORE_COMPONENTS: dict[str, Callable[[Context], float | None]] = {
    "mustHaveCoverage": must_have_coverage,
    "niceToHaveCoverage": nice_to_have_coverage,
    "seniorityFit": seniority_fit,
    "stackOverlap": stack_overlap,
    "domainMatch": domain_match,
    "languageBonus": language_bonus,
    "salaryFit": salary_fit,
    "transparency": transparency,
    "ghostRisk": ghost_risk,
    "commuteDistance": commute_distance_component,
    "officeTransit": office_transit_component,
    "companyFocus": company_focus,
}
assert set(SCORE_COMPONENTS) == set(COMPONENTS), "the scorer and the profile shape disagree"


@dataclass(frozen=True)
class Scored:
    # 0 to 100.
    score: float
    # Each component's value, or None when it had nothing to go on.
    components: dict[str, float | None]
    # The points each gave the score. They add up to it.
    breakdown: dict[str, float]


def score(context: Context) -> Scored:
    weights = context.soft.weights
    unknown = sorted(set(weights) - set(SCORE_COMPONENTS))
    if unknown:
        # Loudly. A misspelt weight would otherwise drop a criterion without a word.
        raise UnknownComponent(f"unknown components: {', '.join(unknown)}")

    components: dict[str, float | None] = {}
    weighted, effective = 0.0, 0.0
    # In a fixed order, so that the same inputs give the same sum to the last digit.
    for name in COMPONENTS:
        weight = weights.get(name, 0)
        if weight <= 0:
            continue
        value = SCORE_COMPONENTS[name](context)
        components[name] = None if value is None else round(value, 6)
        if value is not None:
            weighted += value * weight
            effective += weight

    breakdown = {
        name: round(value * weights[name] / effective * 100, 2)
        for name, value in components.items()
        if value is not None and effective > 0
    }
    total = round(weighted / effective * 100, 2) if effective > 0 else 0.0
    if different_role(context) and total > 0:
        kept = round(total * context.soft.different_role_factor, 2)
        breakdown[DIFFERENT_ROLE] = round(kept - total, 2)
        total = kept
    return Scored(score=total, components=components, breakdown=breakdown)
