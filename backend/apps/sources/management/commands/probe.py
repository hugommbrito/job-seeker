"""`manage.py probe <source> <board>`: ask a live board once and say whether it still answers
in the shape this app reads.

Run by hand, locally or on the server, never in CI: it makes a real request. It goes through
the source's breaker like any other request, so it waits its turn and respects a pause, and it
is recorded in `source_runs` as a probe. It writes nothing to the catalog.
"""

from __future__ import annotations

from collections import Counter
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser

from apps.sources.connectors import BOARD_SOURCES
from apps.sources.http import PoliteClient
from apps.sources.models import RunKind, RunOutcome
from apps.sources.polling import read_board


class Command(BaseCommand):
    help = "Read one live board and report whether its format is the documented one."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("source", choices=sorted(BOARD_SOURCES))
        parser.add_argument("board", help="The company's name on its board (the slug).")

    def handle(self, *args: Any, **options: Any) -> None:
        source = BOARD_SOURCES[options["source"]]
        http = PoliteClient()
        try:
            run, reading = read_board(source, options["board"], http, kind=RunKind.PROBE)
        finally:
            http.close()
        if reading is None:
            raise CommandError(f"{run.outcome.upper()}: {run.error} (run {run.pk})")

        postings = reading.postings
        self.stdout.write(f"{len(postings)} posting(s), {len(reading.unparsable)} not understood")
        reasons = Counter(entry.reason for entry in reading.unparsable)
        for reason, count in reasons.most_common():
            self.stdout.write(f"  not understood, {reason}: {count}")
        # What the ranking will have to work with, as counts only: never a posting's text.
        facts = {
            "with a description": sum(bool(p.description_text) for p in postings),
            "with an address of its own": sum(bool(p.url) for p in postings),
            "with a location": sum(bool(p.location_text) for p in postings),
            "with a city as its own field": sum(bool(p.city) for p in postings),
            "with a structured salary": sum(p.has_salary for p in postings),
            "with a publication date": sum(p.published_at is not None for p in postings),
        }
        for label, count in facts.items():
            self.stdout.write(f"  {label}: {count}")
        workplaces = Counter(p.workplace_type for p in postings)
        summary = ", ".join(f"{kind} {count}" for kind, count in sorted(workplaces.items()))
        self.stdout.write(f"  workplace: {summary}")

        # A board that answers with entries and yields no posting has changed its format, even
        # though every request succeeded.
        if reading.unparsable and not postings:
            run.outcome, run.error = RunOutcome.CHANGED, "nothing understood"
            run.save(update_fields=["outcome", "error"])
            raise CommandError(f"CHANGED: no entry could be read as a posting (run {run.pk})")
        missing = [label for label, count in facts.items() if postings and count == 0][:2]
        self.stdout.write(self.style.SUCCESS(f"OK (run {run.pk})"))
        if "with a description" in missing or "with an address of its own" in missing:
            self.stdout.write(self.style.WARNING("  but no posting has " + " or ".join(missing)))
