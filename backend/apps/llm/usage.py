"""What a person's model calls came to: how many, how they ended, what they cost, day by day.

Read from `llm_calls` in the person's tenant context, so a person sees their own calls and no
one else's. Nothing here reads what was sent or what came back; that is a call's detail.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.conf import settings
from django.db.models import Avg, Count, Max, Sum
from django.db.models.functions import TruncDate

from apps.llm.config import EMBEDDER, daily_calls_per_user, per_day
from apps.llm.models import BILLED, CallOutcome, LlmCall, Origin
from apps.llm.registry import AI_TASKS
from apps.profiles.models import Profile

# Reached the model and came back unusable, or never reached it.
FAILED = frozenset(
    {CallOutcome.REFUSED, CallOutcome.TRUNCATED, CallOutcome.INVALID, CallOutcome.ERROR}
)
NOT_SENT = frozenset(
    {CallOutcome.UNAVAILABLE, CallOutcome.OVER_BUDGET, CallOutcome.DENIED, CallOutcome.PAUSED}
)


@dataclass
class Totals:
    calls: int = 0
    # Reached the model and were paid for, whatever came back: what the daily limit counts.
    billed: int = 0
    answered: int = 0
    failed: int = 0
    not_sent: int = 0
    by_outcome: dict[str, int] = field(default_factory=dict)
    # The machine-readable reason of each failure, with how often it happened.
    errors: dict[str, int] = field(default_factory=dict)
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    cost_usd: Decimal = Decimal(0)
    average_latency_ms: int | None = None
    last_call_at: datetime | None = None

    @property
    def cache_hit_rate(self) -> float | None:
        """The share of the prompt read from the cache, of all the prompt sent."""
        prompt = self.input_tokens + self.cache_read_tokens + self.cache_write_tokens
        return round(self.cache_read_tokens / prompt, 4) if prompt else None

    @property
    def cost_per_answer(self) -> Decimal | None:
        """What each usable answer cost, failures included in the cost."""
        if not self.answered:
            return None
        return (self.cost_usd / self.answered).quantize(Decimal("0.000001"))


def totals(task: str | None, since: datetime, until: datetime | None = None) -> Totals:
    """In a tenant context: the person's calls since then (and before ``until``, when given),
    for one task or all of them."""
    calls = LlmCall.objects.filter(created_at__gte=since)
    if until is not None:
        calls = calls.filter(created_at__lt=until)
    if task:
        calls = calls.filter(task=task)
    result = Totals()
    rows = calls.values("outcome").annotate(
        n=Count("id"),
        input_tokens=Sum("input_tokens"),
        output_tokens=Sum("output_tokens"),
        cache_read=Sum("cache_read_input_tokens"),
        cache_write=Sum("cache_creation_input_tokens"),
        cost=Sum("estimated_cost_usd"),
    )
    for row in rows:
        outcome = row["outcome"]
        result.by_outcome[outcome] = row["n"]
        result.calls += row["n"]
        if outcome in BILLED:
            result.billed += row["n"]
        if outcome == CallOutcome.OK:
            result.answered += row["n"]
        elif outcome in FAILED:
            result.failed += row["n"]
        elif outcome in NOT_SENT or outcome not in BILLED:
            result.not_sent += row["n"]
        result.input_tokens += row["input_tokens"] or 0
        result.output_tokens += row["output_tokens"] or 0
        result.cache_read_tokens += row["cache_read"] or 0
        result.cache_write_tokens += row["cache_write"] or 0
        result.cost_usd += row["cost"] or Decimal(0)
    result.errors = {
        row["error"]: row["n"]
        for row in calls.exclude(error="")
        .exclude(outcome=CallOutcome.OK)
        .values("error")
        .annotate(n=Count("id"))
        .order_by("-n", "error")
    }
    latest = calls.aggregate(latency=Avg("latency_ms"), last=Max("created_at"))
    result.average_latency_ms = round(latest["latency"]) if latest["latency"] else None
    result.last_call_at = latest["last"]
    return result


def person_zone() -> ZoneInfo:
    """In a tenant context: the person's time zone, for what counts as one day."""
    profile = Profile.objects.first()
    try:
        return ZoneInfo(profile.timezone if profile else settings.TIME_ZONE)
    except ZoneInfoNotFoundError, ValueError:
        return ZoneInfo(settings.TIME_ZONE)


@dataclass
class Day:
    day: date
    answered: int = 0
    failed: int = 0
    not_sent: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: Decimal = Decimal(0)


def history(task: str | None, days: int, now: datetime) -> list[Day]:
    """In a tenant context: the person's calls a day at a time, oldest first, every day of the
    window listed even when nothing was called."""
    zone = person_zone()
    today = now.astimezone(zone).date()
    first = today - timedelta(days=days - 1)
    since = datetime.combine(first, datetime.min.time(), tzinfo=zone)
    calls = LlmCall.objects.filter(created_at__gte=since)
    if task:
        calls = calls.filter(task=task)
    by_day = {first + timedelta(days=n): Day(first + timedelta(days=n)) for n in range(days)}
    rows = (
        calls.annotate(day=TruncDate("created_at", tzinfo=zone))
        .values("day", "outcome")
        .annotate(
            n=Count("id"),
            input_tokens=Sum("input_tokens"),
            output_tokens=Sum("output_tokens"),
            cost=Sum("estimated_cost_usd"),
        )
    )
    for row in rows:
        entry = by_day.get(row["day"])
        if entry is None:
            continue
        outcome = row["outcome"]
        if outcome == CallOutcome.OK:
            entry.answered += row["n"]
        elif outcome in FAILED:
            entry.failed += row["n"]
        else:
            entry.not_sent += row["n"]
        entry.input_tokens += row["input_tokens"] or 0
        entry.output_tokens += row["output_tokens"] or 0
        entry.cost_usd += row["cost"] or Decimal(0)
    return [by_day[day] for day in sorted(by_day)]


@dataclass(frozen=True)
class TaskLimit:
    task: str
    origin: Origin
    # None: the task has no limit of its own for this origin, only the account's.
    limit: int | None
    used: int


@dataclass(frozen=True)
class Limits:
    # Calls that reached the model in any 24 hours, every task together, and how many are used.
    daily_calls: int
    daily_calls_used: int
    # Each task's own limit and use, for each origin its calls can have.
    tasks: list[TaskLimit]


def limits(now: datetime) -> Limits:
    """In a tenant context: the person's daily limits and how much of each the last day used."""
    since = now - timedelta(days=1)
    counted = LlmCall.objects.filter(created_at__gte=since, outcome__in=BILLED).exclude(
        task=EMBEDDER
    )
    used = {
        (row["task"], row["origin"]): row["n"]
        for row in counted.values("task", "origin").annotate(n=Count("id"))
    }
    return Limits(
        daily_calls=daily_calls_per_user(),
        daily_calls_used=sum(used.values()),
        tasks=[
            TaskLimit(
                task.name, origin, per_day(task.name, origin), used.get((task.name, origin), 0)
            )
            for task in AI_TASKS.values()
            if task.name != EMBEDDER
            for origin in Origin
            if origin in task.origins
        ],
    )
