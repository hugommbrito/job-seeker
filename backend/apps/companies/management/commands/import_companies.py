"""`manage.py import_companies <file.json>`: load companies and offices into the shared catalog.

The file is `{"companies": [{"name": ..., "ats_type": ..., "ats_slug": ..., "tags": [...],
"offices": [{"address": ..., "latitude": ..., "longitude": ...}]}]}`. It is validated whole
before anything is written, and loading it again changes nothing. `--dry-run` reports what would
change and writes nothing.

Nobody is made to follow anything: the catalog is shared, and each person chooses from it.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pydantic
from django.core.management.base import BaseCommand, CommandError, CommandParser

from apps.companies import importing


class Command(BaseCommand):
    help = "Load companies and their offices into the shared catalog from a JSON file."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("file", type=Path)
        parser.add_argument("--dry-run", action="store_true", help="Report, and write nothing.")

    def handle(self, *args: Any, **options: Any) -> None:
        path: Path = options["file"]
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except OSError as error:
            raise CommandError(f"Could not read the file: {type(error).__name__}") from error
        except ValueError as error:
            raise CommandError("The file is not JSON.") from error
        try:
            catalog = importing.parse(data)
        except pydantic.ValidationError as error:
            # Where each problem is, without echoing the file's values.
            problems = [
                f"{'.'.join(str(part) for part in item['loc'])}: {item['msg']}"
                for item in error.errors(include_input=False)
            ]
            raise CommandError("The file is not valid:\n  " + "\n  ".join(problems)) from error

        counts = importing.load(catalog, dry_run=options["dry_run"])
        prefix = "Would have: " if options["dry_run"] else ""
        summary = ", ".join(f"{count} {name.replace('_', ' ')}" for name, count in counts.items())
        self.stdout.write(self.style.SUCCESS(f"{prefix}{summary}"))
