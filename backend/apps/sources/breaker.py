"""Each source's breaker and pacing, kept in the database.

Ported from the rental monitor's `sources/rate-limiter.ts`. There the state lived in the
process, which a single long-lived process could afford. Here the worker has several processes
and is replaced at every deploy, so the state is a row: a pause survives a restart, and the gap
between two requests holds whichever process makes them.

The rules, with their reasons:

* A floor between requests to one source, plus a random extra. The extra is added, never a
  replacement: the floor is what the source tolerates, and the randomness only keeps the
  interval from being a machine's signature.
* A 429 or a 403 pauses the source at once. Waiting for a third strike would mean two more
  requests it had already refused.
* Three failures in a row pause it too, for a shorter time: something is wrong, and poking a
  broken source helps nobody.
* A pause ends by itself. A paused source that never recovers is only a broken monitor; the
  silence in between is the apology.
"""

from __future__ import annotations

import random
import time
from collections.abc import Callable
from datetime import datetime, timedelta

from django.db import transaction
from django.utils import timezone

from apps.sources.http import RateLimited, SourceHttpError
from apps.sources.models import SourceState

MAX_CONSECUTIVE_FAILURES = 3
# After a refusal: one polling interval of silence. After repeated failures: an hour.
REFUSED_COOLDOWN = timedelta(hours=6)
FAILING_COOLDOWN = timedelta(hours=1)
# The longest a caller will wait for its turn. Longer than this, another process is busy with
# the source and this one should come back later instead of sleeping in a worker.
MAX_WAIT = timedelta(seconds=30)


def wait_for(seconds: float) -> None:
    """Wait for this request's turn. A function of its own so that tests do not really wait."""
    time.sleep(seconds)


class SourcePaused(Exception):
    """The source is not being asked right now. ``reason`` is machine-readable."""

    def __init__(self, source: str, reason: str) -> None:
        super().__init__(f"{source} is paused: {reason}")
        self.source = source
        self.reason = reason


class Breaker:
    def __init__(
        self,
        source: str,
        *,
        min_interval: timedelta,
        jitter: timedelta = timedelta(0),
        rng: Callable[[], float] = random.random,
    ) -> None:
        self.source = source
        self.min_interval = min_interval
        self.jitter = jitter
        self._rng = rng

    def _locked(self) -> SourceState:
        SourceState.objects.get_or_create(source=self.source)
        return SourceState.objects.select_for_update().get(source=self.source)

    def _claim(self, now: datetime) -> float:
        """Reserve the next slot and return how many seconds to wait for it."""
        with transaction.atomic():
            state = self._locked()
            if state.paused_until is not None:
                if state.paused_until > now:
                    raise SourcePaused(self.source, state.pause_reason or "paused")
                # Cooled down: the pause ends, and the next failure starts counting afresh.
                state.paused_at = state.paused_until = state.alerted_at = None
                state.pause_reason = ""
                state.consecutive_failures = 0
            slot = max(now, state.next_request_at or now)
            if slot - now > MAX_WAIT:
                state.save()
                raise SourcePaused(self.source, "busy")
            gap = self.min_interval + self.jitter * self._rng()
            state.next_request_at = slot + gap
            state.save()
        return (slot - now).total_seconds()

    def _pause(self, reason: str, cooldown: timedelta) -> None:
        with transaction.atomic():
            state = self._locked()
            now = timezone.now()
            state.consecutive_failures = max(state.consecutive_failures, MAX_CONSECUTIVE_FAILURES)
            state.paused_at = now
            state.paused_until = now + cooldown
            state.pause_reason = reason
            state.alerted_at = None
            state.save()

    def run[ResultT](self, request: Callable[[], ResultT]) -> ResultT:
        """Make one request to the source in its turn. Call it outside any transaction.

        Raises ``SourcePaused`` without asking when the source is paused, and after asking when
        the answer is what pauses it. Any other failure is raised as it came.
        """
        wait = self._claim(timezone.now())
        if wait > 0:
            wait_for(wait)
        try:
            result = request()
        except RateLimited as refusal:
            self._pause(refusal.reason, REFUSED_COOLDOWN)
            raise SourcePaused(self.source, refusal.reason) from refusal
        except SourceHttpError:
            with transaction.atomic():
                state = self._locked()
                state.consecutive_failures += 1
                failures = state.consecutive_failures
                state.save()
            if failures >= MAX_CONSECUTIVE_FAILURES:
                self._pause("failures", FAILING_COOLDOWN)
                raise SourcePaused(self.source, "failures") from None
            raise
        SourceState.objects.filter(source=self.source).update(consecutive_failures=0)
        return result


def newly_paused(now: datetime | None = None) -> list[SourceState]:
    """Sources paused now that nobody has been told about, each marked as told.

    Once per pause, not once per run: an outage that announced itself every quarter of an hour
    would become the noise that makes the alert worth ignoring.
    """
    now = now or timezone.now()
    with transaction.atomic():
        states = list(
            SourceState.objects.select_for_update().filter(
                paused_until__gt=now, alerted_at__isnull=True
            )
        )
        for state in states:
            state.alerted_at = now
            state.save(update_fields=["alerted_at", "updated_at"])
    return states
