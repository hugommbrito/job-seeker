"""`manage.py check_cv_pdf`: prove that this image can make a CV the way the app checks it.

Lays out a made-up CV that is too long, in English and in French, and checks each result as a
real build is checked: two pages at most once bullets are dropped, the template's font used,
no image, and a text layer that reads back as printed. Touches no database and calls nothing
outside. Run it in the worker's container after a deploy, or locally against `make image`.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser

from apps.cv import canadian
from apps.cv.document import LANGUAGES
from apps.cv.pdf import FONT_FAMILY, MAX_PAGES, RenderError, WeasyRenderer, fit
from apps.cv.sample import sample


class Command(BaseCommand):
    help = "Lay out a made-up CV in each language and check the PDF (no database, no network)."
    requires_system_checks: list[str] = []

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument(
            "--out", type=Path, help="Also write each PDF into this directory, to look at."
        )

    def handle(self, *args: Any, **options: Any) -> None:
        try:
            renderer = WeasyRenderer()
        except RenderError as error:
            raise CommandError(str(error)) from error

        failed = False
        for language in LANGUAGES:
            cv = sample(language)
            result = fit(cv, renderer)
            problems = result.problems + canadian.problems(result.cv)
            if not result.dropped:
                # The sample is written to overflow; fitting without dropping means the page
                # count is not being read.
                problems.append("nothing_dropped")
            self.stdout.write(
                f"{language}: {result.pages} page(s) of at most {MAX_PAGES}, "
                f"{len(result.dropped)} of {len(cv.bullets())} bullets dropped to fit"
            )
            self.stdout.write(f"  fonts: {', '.join(result.fonts) or 'none'}")
            self.stdout.write(f"  text layer: {'matches' if result.text.matches else 'DIFFERS'}")
            if not result.text.matches:
                self.stdout.write(f"    expected: …{result.text.expected_near}…")
                self.stdout.write(f"    found:    …{result.text.found_near}…")
            if options["out"]:
                options["out"].mkdir(parents=True, exist_ok=True)
                target = options["out"] / f"sample-{language}.pdf"
                target.write_bytes(result.pdf)
                self.stdout.write(f"  written to {target}")
            if problems:
                failed = True
                self.stdout.write(f"  PROBLEMS: {', '.join(problems)}")
        if failed:
            raise CommandError(f"The PDF check failed (expected font: {FONT_FAMILY}).")
        self.stdout.write("OK")
