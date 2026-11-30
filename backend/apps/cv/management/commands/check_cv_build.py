"""`manage.py check_cv_build`: check a CV on file again, line by line, against the bank and its PDF.

The acceptance of Phase 3, re-runnable: every line on the CV traces to bank bullets, no line
claims a higher evidence level than its bullets, every rewrite still passes the checks, the PDF
has at most two pages and its text layer matches. Reads only; asks no model, renders nothing.
"""

from __future__ import annotations

from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser

from apps.accounts.models import User
from apps.cv import acceptance
from apps.cv.models import BuildStatus, CvBuild
from apps.tenancy.context import tenant_context


class Command(BaseCommand):
    help = "Check a filed CV against the bank and its own PDF (reads only)."

    def add_arguments(self, parser: CommandParser) -> None:
        who = parser.add_mutually_exclusive_group(required=True)
        who.add_argument("--user-id", type=int)
        who.add_argument("--email", help="The address the person signs in with.")
        parser.add_argument("--build-id", type=int, help="By default, their latest CV on file.")

    def handle(self, *args: Any, **options: Any) -> None:
        users = User.objects.all()
        user = (
            users.filter(pk=options["user_id"]).first()
            if options["user_id"] is not None
            else users.filter(email__iexact=options["email"]).first()
        )
        if user is None:
            raise CommandError("No such user.")
        with tenant_context(user.pk):
            builds = CvBuild.objects.filter(status=BuildStatus.FINAL).select_related(
                "document", "application"
            )
            build = (
                builds.filter(pk=options["build_id"]).first()
                if options["build_id"] is not None
                else builds.order_by("-finalised_at", "-id").first()
            )
            if build is None:
                raise CommandError("No CV on file with that id for that person.")
            report = acceptance.check(build)
        self.stdout.write(f"CV {build.pk}, {build.language}, filed {build.finalised_at:%Y-%m-%d}")
        for line in report.lines:
            self.stdout.write(f"  {line}")
        if not report.passed:
            for problem in report.problems:
                self.stdout.write(f"  PROBLEM {problem}")
            raise CommandError("The CV on file does not hold.")
        self.stdout.write("OK")
