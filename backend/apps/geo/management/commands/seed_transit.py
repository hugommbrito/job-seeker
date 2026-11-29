"""`manage.py seed_transit`: replace the transit stops with a fresh copy from OpenStreetMap.

Run by hand, on the server or locally, never in CI: it asks the public Overpass API four
questions, each of which may take a minute or two to answer. A thinned-out answer is refused
and the stops already stored are kept. `--dry-run` asks and checks, and writes nothing.

Data © OpenStreetMap contributors, Open Database License.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.utils import timezone

from apps.geo import transit
from apps.geo.models import TransitMode
from apps.sources.breaker import Breaker, SourcePaused
from apps.sources.http import PoliteClient, SourceHttpError
from apps.sources.models import Source


class Command(BaseCommand):
    help = "Seed the transit stops of Greater Toronto from OpenStreetMap (four slow requests)."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--dry-run", action="store_true", help="Ask and check; write nothing.")

    def handle(self, *args: Any, **options: Any) -> None:
        http = PoliteClient()
        # Overpass is a shared public service: one question at a time, with a pause between.
        breaker = Breaker(
            Source.OVERPASS, min_interval=timedelta(seconds=10), jitter=timedelta(seconds=5)
        )

        def ask(query: str) -> Any:
            return breaker.run(
                lambda: http.get_json(
                    transit.OVERPASS_URL, {"data": query}, timeout=transit.QUERY_TIMEOUT_SECONDS
                )
            )

        try:
            stops = transit.parse(transit.fetch(ask))
        except SourcePaused as paused:
            raise CommandError(f"Overpass is paused: {paused.reason}. Try again later.") from paused
        except SourceHttpError as failure:
            raise CommandError(f"Overpass could not be read: {failure.reason}") from failure
        except transit.SeedRefused as refused:
            raise CommandError(str(refused)) from refused
        finally:
            http.close()

        found = transit.problems(stops)
        for mode in TransitMode:
            count = sum(stop.mode == mode for stop in stops)
            self.stdout.write(f"  {mode.label}: {count}")
        for line in transit.REQUIRED_LINE_STOPS:
            self.stdout.write(f"  Line {line}: {sum(line in stop.lines for stop in stops)}")
        if found:
            raise CommandError(
                "The transit seed looks thinned out; nothing was written:\n  " + "\n  ".join(found)
            )
        if options["dry_run"]:
            self.stdout.write(self.style.SUCCESS(f"Would write {len(stops)} stops."))
            return
        transit.write(stops, timezone.now())
        self.stdout.write(
            self.style.SUCCESS(
                f"Wrote {len(stops)} stops. Data © OpenStreetMap contributors (ODbL)."
            )
        )
