"""`manage.py mail_replay`: run a set of messages through email reading, in a clean account.

    manage.py mail_replay --set evals/mail/synthetic-v1.json          # the plan only
    manage.py mail_replay --set evals/mail/synthetic-v1.json --run    # scripted answers: free
    manage.py mail_replay --set - --run < private/mail/replay.json      # a real set: paid calls
    manage.py mail_replay --set ... --run --ask-model                  # ignore scripted answers

The phase's acceptance (plan, Phase 4). Nothing is created or sent without `--run`. With it, a
temporary member account is made, the set's applications are created in it, each message goes
through the sender list, the model (or its scripted answer) and linking, and each proposal is
compared with what the set expects. The account and everything it owned are deleted at the end
unless `--keep`. It prints, per message, its key and what came of it: never a message's text.
"""

from __future__ import annotations

import sys
from typing import Any

import pydantic
from django.core.management.base import BaseCommand, CommandError, CommandParser

from apps.mail import replay


class Command(BaseCommand):
    help = (
        "Replay a set of messages through email reading. Creates and sends nothing without --run."
    )

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--set", required=True, help="A replay set's file, or - for stdin.")
        parser.add_argument(
            "--run", action="store_true", help="Replay it. Messages without an answer cost a call."
        )
        parser.add_argument(
            "--ask-model",
            action="store_true",
            help="Ask the model about every message, even those with a scripted answer.",
        )
        parser.add_argument(
            "--keep", action="store_true", help="Keep the temporary account, to look at it."
        )

    def handle(self, *args: Any, **options: Any) -> None:
        try:
            text = sys.stdin.read() if options["set"] == "-" else replay.read_set(options["set"])
            data = replay.load_set(text)
        except OSError as error:
            raise CommandError(f"Could not read the set: {error.strerror}.") from error
        except pydantic.ValidationError as error:
            raise CommandError(f"Not a replay set: {error.error_count()} problem(s).") from error
        calls = replay.calls_needed(data, ask_model=options["ask_model"])
        self.stdout.write(
            f"Set {data.name!r}{', synthetic' if data.synthetic else ''}: "
            f"{len(data.applications)} application(s), {len(data.messages)} message(s), "
            f"{calls} model call(s)."
        )
        if not options["run"]:
            self.stdout.write("Nothing was created or sent. Add --run to replay it.")
            return
        results = replay.replay(data, ask_model=options["ask_model"], keep=options["keep"])
        for result in results:
            got = (
                "kept out"
                if not result.admitted
                else (f"{result.kind or '-'} -> {result.application or '-'} ({result.link or '-'})")
            )
            issues = f" [left out: {', '.join(result.issues)}]" if result.issues else ""
            if result.ok:
                self.stdout.write(f"{result.key}: ok | {got}{issues}")
            else:
                self.stdout.write(
                    f"{result.key}: MISMATCH | {got}{issues} | {'; '.join(result.problems)}"
                )
        right = sum(result.ok for result in results)
        self.stdout.write(f"{right} of {len(results)} as expected.")
        if options["keep"]:
            self.stdout.write("The temporary account was kept.")
        if right != len(results):
            raise CommandError("Some messages did not give what the set expects.")
        self.stdout.write("OK")
