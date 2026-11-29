"""`manage.py freeze_labels`: copy one person's labels into a set an evaluation can be run on.

    manage.py freeze_labels --owner --name v1 > labels-v1.json

The set is printed, and nothing is changed. It holds the labelled postings, the person's
evidence and their ranking settings as they are today, so that an evaluation run next month
measures the same thing. It is that person's data: keep the file out of the repository
(`private/evals/` is where the plan puts it). Their home's coordinates are left out unless
asked for, and without them the distance from home is simply not part of the score.
"""

from __future__ import annotations

from typing import Any

import pydantic
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError, CommandParser

from apps.accounts.models import Role, User
from apps.ranking import evaluation
from apps.ranking.models import Stratum


class Command(BaseCommand):
    help = "Print one person's labels as a frozen evaluation set (read-only)."

    def add_arguments(self, parser: CommandParser) -> None:
        who = parser.add_mutually_exclusive_group(required=True)
        who.add_argument("--user-id", type=int)
        who.add_argument("--owner", action="store_true", help="The instance's one owner.")
        parser.add_argument("--name", required=True, help="The set's version, such as v1.")
        parser.add_argument(
            "--with-home",
            action="store_true",
            help="Include the home's coordinates, so the commute is scored as it really is.",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        if options["owner"]:
            owners = list(User.objects.filter(role=Role.OWNER)[:2])
            if len(owners) != 1:
                raise CommandError("--owner needs exactly one owner here; use --user-id.")
            user = owners[0]
        else:
            found = User.objects.filter(pk=options["user_id"]).exclude(role=Role.DEMO).first()
            if found is None:
                raise CommandError("No such user.")
            user = found
        try:
            frozen = evaluation.freeze(
                user.pk,
                options["name"],
                settings.DEFAULT_CURRENCY,
                with_home=options["with_home"],
            )
        except evaluation.NothingToFreeze as error:
            raise CommandError(f"Nothing to freeze: {error}.") from error
        except pydantic.ValidationError as error:
            raise CommandError("The stored ranking settings are invalid.") from error
        self.stdout.write(frozen.model_dump_json(indent=1))
        # Counts only, and on the other stream, so that the set itself can be redirected.
        by_stratum = {
            stratum: sum(case.stratum == stratum for case in frozen.cases)
            for stratum in Stratum.values
        }
        self.stderr.write(f"{len(frozen.cases)} case(s) frozen: {by_stratum}")
