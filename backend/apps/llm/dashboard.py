"""A person's model calls over a period, summed for the AI usage dashboard (ADR 0059).

Read from `llm_calls` in the person's tenant context, so a person sees their own calls and no
one else's. Days and hours are the person's own, in their time zone. Nothing here reads what
was sent or what came back.
"""

from __future__ import annotations

import calendar
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal

from django.conf import settings
from django.db.models import Count, Q, QuerySet, Sum
from django.db.models.functions import ExtractHour, TruncDate

from apps.llm.models import BILLED, CallOutcome, LlmCall, Origin
from apps.llm.registry import AI_TASKS
from apps.llm.usage import FAILED, Totals, person_zone, totals

PERIODS = (7, 30, 90)

# What the work a call was for, from the kind of entity it was made for: the grouping a person
# thinks in ("what did the feed cost?"), across the tasks that do it.
WORK_OF_ENTITY = {
    "job_posting": "feed",
    "posting_score": "feed",
    "embedding_batch": "feed",
    "application": "applications",
    "posting_analysis": "applications",
    "cv_build": "cvs",
    "cover_letter": "letters",
    "application_form": "forms",
    "mail_message": "email",
    "watch": "tags",
    "user_posting": "added",
    "experience_import": "imports",
    "office_lookup": "offices",
}
WORK_LABELS = {
    "feed": "The feed: reading, ordering and judging postings",
    "applications": "Analysing a posting for an application",
    "cvs": "Tailored CVs",
    "letters": "Cover letters",
    "forms": "Answering an application form",
    "email": "Reading email",
    "tags": "Suggesting sector tags",
    "added": "Reading a posting you added",
    "imports": "Reading a CV into the experience bank",
    "offices": "Looking an office up",
    "other": "Other",
}
ORIGIN_LABELS = {Origin.AUTOMATIC: "On a schedule", Origin.ASKED: "When you ask"}


@dataclass
class Group:
    """One row of a grouping: a task, a model, a kind of work or an origin."""

    key: str
    label: str
    calls: int = 0
    billed: int = 0
    answered: int = 0
    failed: int = 0
    not_sent: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    cost_usd: Decimal = Decimal(0)


@dataclass
class OriginDay:
    day: date
    # Calls that reached the model, and what every call cost, apart by origin.
    automatic_calls: int = 0
    asked_calls: int = 0
    automatic_cost_usd: Decimal = Decimal(0)
    asked_cost_usd: Decimal = Decimal(0)


@dataclass
class OriginHour:
    hour: int
    automatic: int = 0
    asked: int = 0


@dataclass(frozen=True)
class Month:
    cost_usd: Decimal
    # At the pace of the month so far; none in its first hours, when a pace means nothing.
    projected_usd: Decimal | None
    day: int
    days_in_month: int


@dataclass
class Dashboard:
    days: int
    first_day: date
    last_day: date
    totals: Totals
    previous: Totals
    month: Month
    daily: list[OriginDay]
    hours: list[OriginHour]
    groups: dict[str, list[Group]] = field(default_factory=dict)


def _model_of(alias_models: dict[str, str]) -> Callable[[dict[str, str]], str]:
    def key(row: dict[str, str]) -> str:
        # A call not sent has no reported model: the one its alias names, so that it is listed
        # beside the calls that model answered.
        return row["model"] or alias_models.get(row["alias"], "") or "unknown"

    return key


def _groups(
    calls: QuerySet[LlmCall],
    fields: tuple[str, ...],
    key_of: Callable[[dict[str, str]], str],
    label_of: Callable[[str], str],
) -> list[Group]:
    """The calls summed by a key made from ``fields``, largest cost first."""
    found: dict[str, Group] = {}
    rows = calls.values(*fields, "outcome").annotate(
        n=Count("id"),
        input_tokens=Sum("input_tokens"),
        output_tokens=Sum("output_tokens"),
        cache_read=Sum("cache_read_input_tokens"),
        cache_write=Sum("cache_creation_input_tokens"),
        cost=Sum("estimated_cost_usd"),
    )
    for row in rows:
        key = key_of(row)
        group = found.setdefault(key, Group(key=key, label=label_of(key)))
        outcome = row["outcome"]
        group.calls += row["n"]
        if outcome in BILLED:
            group.billed += row["n"]
        if outcome == CallOutcome.OK:
            group.answered += row["n"]
        elif outcome in FAILED:
            group.failed += row["n"]
        elif outcome not in BILLED:
            group.not_sent += row["n"]
        group.input_tokens += row["input_tokens"] or 0
        group.output_tokens += row["output_tokens"] or 0
        group.cache_read_tokens += row["cache_read"] or 0
        group.cache_write_tokens += row["cache_write"] or 0
        group.cost_usd += row["cost"] or Decimal(0)
    return sorted(found.values(), key=lambda group: (-group.cost_usd, -group.calls, group.key))


def _month(now: datetime) -> Month:
    zone = person_zone()
    local = now.astimezone(zone)
    start = datetime.combine(local.date().replace(day=1), datetime.min.time(), tzinfo=zone)
    cost = LlmCall.objects.filter(created_at__gte=start).aggregate(cost=Sum("estimated_cost_usd"))
    spent = cost["cost"] or Decimal(0)
    days_in_month = calendar.monthrange(local.year, local.month)[1]
    elapsed = (now - start).total_seconds() / 86400
    projected = (
        (spent / Decimal(elapsed) * days_in_month).quantize(Decimal("0.01"))
        if elapsed >= 1
        else None
    )
    return Month(spent, projected, local.day, days_in_month)


def dashboard(days: int, now: datetime) -> Dashboard:
    """In a tenant context: the person's calls over the last ``days`` days, today included, and
    the same number of days before them, to compare."""
    zone = person_zone()
    today = now.astimezone(zone).date()
    first = today - timedelta(days=days - 1)
    since = datetime.combine(first, datetime.min.time(), tzinfo=zone)
    before = datetime.combine(first - timedelta(days=days), datetime.min.time(), tzinfo=zone)
    calls = LlmCall.objects.filter(created_at__gte=since)

    daily = {first + timedelta(days=n): OriginDay(first + timedelta(days=n)) for n in range(days)}
    for row in (
        calls.annotate(day=TruncDate("created_at", tzinfo=zone))
        .values("day", "origin")
        .annotate(
            billed=Count("id", filter=Q(outcome__in=BILLED)),
            cost=Sum("estimated_cost_usd"),
        )
    ):
        entry = daily.get(row["day"])
        if entry is None:
            continue
        cost = row["cost"] or Decimal(0)
        if row["origin"] == Origin.ASKED:
            entry.asked_calls += row["billed"]
            entry.asked_cost_usd += cost
        else:
            entry.automatic_calls += row["billed"]
            entry.automatic_cost_usd += cost

    hours = {hour: OriginHour(hour) for hour in range(24)}
    for by_hour in (
        calls.filter(outcome__in=BILLED)
        .annotate(hour=ExtractHour("created_at", tzinfo=zone))
        .values("hour", "origin")
        .annotate(n=Count("id"))
    ):
        if by_hour["origin"] == Origin.ASKED:
            hours[by_hour["hour"]].asked += by_hour["n"]
        else:
            hours[by_hour["hour"]].automatic += by_hour["n"]

    alias_models = dict(settings.LLM_GATEWAY_ALIASES)
    return Dashboard(
        days=days,
        first_day=first,
        last_day=today,
        totals=totals(None, since),
        previous=totals(None, before, since),
        month=_month(now),
        daily=[daily[day] for day in sorted(daily)],
        hours=[hours[hour] for hour in range(24)],
        groups={
            "task": _groups(
                calls,
                ("task",),
                lambda row: row["task"],
                lambda key: AI_TASKS[key].label if key in AI_TASKS else key,
            ),
            "model": _groups(calls, ("model", "alias"), _model_of(alias_models), lambda key: key),
            "work": _groups(
                calls,
                ("entity_type",),
                lambda row: WORK_OF_ENTITY.get(row["entity_type"], "other"),
                lambda key: WORK_LABELS[key],
            ),
            "origin": _groups(
                calls,
                ("origin",),
                lambda row: row["origin"],
                lambda key: ORIGIN_LABELS.get(Origin(key), key),
            ),
        },
    )
