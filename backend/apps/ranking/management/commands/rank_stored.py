"""`manage.py rank_stored`: compute every stored score again, with no call to anywhere.

For after a weight or a preference has changed: the verdicts and the reading of each posting
are already stored, so the new scores cost nothing. It asks no model, fetches nothing and
notifies nobody. Run twice on the same day it prints the same lines, to the last character,
which is how its being reproducible is checked.
"""

from __future__ import annotations

import json
from typing import Any

import pydantic
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError, CommandParser

from apps.accounts.models import Role, User
from apps.ranking import judging


class Command(BaseCommand):
    help = "Recompute every judged posting's score from stored verdicts (no network, no alerts)."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--user-id", type=int, help="One person only; everyone otherwise.")

    def handle(self, *args: Any, **options: Any) -> None:
        users = User.objects.exclude(role=Role.DEMO).order_by("pk")
        if options["user_id"] is not None:
            users = users.filter(pk=options["user_id"])
            if not users.exists():
                raise CommandError("No such user.")
        total = 0
        for user_id in users.values_list("pk", flat=True):
            try:
                results = judging.rescore(user_id, settings.DEFAULT_CURRENCY)
            except pydantic.ValidationError as error:
                raise CommandError(
                    f"User {user_id}: the stored ranking settings are invalid."
                ) from error
            for posting_id, score, breakdown in results:
                # Ids and numbers only: nothing of a posting's text or a person's evidence.
                parts = json.dumps(breakdown, sort_keys=True, separators=(",", ":"))
                self.stdout.write(f"user {user_id} posting {posting_id} {score:.2f} {parts}")
            total += len(results)
        self.stdout.write(f"{total} score(s) recomputed")
