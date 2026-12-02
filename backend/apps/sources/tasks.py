"""Scheduled work on the sources."""

from __future__ import annotations

from celery import shared_task

from apps.operations.runs import recorded
from apps.sources import discovery, polling, searching
from apps.sources.http import PoliteClient


@shared_task(name="sources.poll_boards")
def poll_boards() -> None:
    with recorded("sources.poll_boards") as counts:
        http = PoliteClient()
        try:
            counts.update(polling.poll_due(http))
        finally:
            http.close()
            # Also after a failure: a pause the owner never hears about is the worst kind.
            counts["alerts"] = polling.alert_paused()


@shared_task(name="sources.discover_companies")
def discover_companies() -> None:
    with recorded("sources.discover_companies") as counts:
        http = PoliteClient()
        try:
            counts.update(discovery.discover(http))
        finally:
            http.close()
            counts["alerts"] = polling.alert_paused()


@shared_task(name="sources.run_saved_searches")
def run_saved_searches() -> None:
    with recorded("sources.run_saved_searches") as counts:
        http = PoliteClient()
        try:
            counts.update(searching.run_due_searches(http))
        finally:
            http.close()
            counts["alerts"] = polling.alert_paused()
