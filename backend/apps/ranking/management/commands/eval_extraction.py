"""`manage.py eval_extraction`: measure the reading of postings on a small set with known facts.

    manage.py eval_extraction --set evals/extraction/synthetic-v1.json          # the plan only
    manage.py eval_extraction --set - --run < evals/extraction/synthetic-v1.json
    manage.py eval_extraction --set ... --run \\
        --variant small:extractor=some-other-alias --max-drop 0.05

The same rules as `eval_ranking`: nothing is sent without `--run`, a comparison needs its
threshold first, and a call that failed is left out and counted, never scored.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pydantic
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError, CommandParser

from apps.llm import gateway as gateway_module
from apps.ranking import evaluation
from apps.ranking.evaluation import SERVICE_FAILURES, ReadingSet, Variant
from apps.ranking.management.commands.eval_ranking import (
    BASELINE,
    describe_decision,
    describe_metric,
    parse_variant,
    spend_of,
)


class Command(BaseCommand):
    help = "Measure the reading of postings against known facts. Sends nothing without --run."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--set", required=True, help="A reading set's file, or - for stdin.")
        parser.add_argument("--variant", action="append", default=[], help="name:extractor=alias")
        parser.add_argument("--repeats", type=int, default=3)
        parser.add_argument("--max-drop", type=float, help="Fixed before the run.")
        parser.add_argument("--workers", type=int, default=4)
        parser.add_argument("--draws", type=int, default=2000)
        parser.add_argument("--seed", type=int, default=0)
        parser.add_argument("--run", action="store_true", help="Make the calls. Costs money.")

    def handle(self, *args: Any, **options: Any) -> None:
        try:
            text = sys.stdin.read() if options["set"] == "-" else Path(options["set"]).read_text()
            cases = ReadingSet.model_validate_json(text)
        except OSError as error:
            raise CommandError(f"Could not read the set: {error.strerror}.") from error
        except pydantic.ValidationError as error:
            raise CommandError("Not a reading set.") from error
        variants = [Variant(BASELINE), *map(parse_variant, options["variant"])]
        if any(set(variant.models) - {"extractor"} for variant in variants):
            raise CommandError("Only the extractor is asked here: name:extractor=alias.")
        if len(variants) > 1 and options["max_drop"] is None:
            raise CommandError("Comparing needs --max-drop, fixed before the run.")
        repeats = max(1, options["repeats"])

        self.stdout.write(
            f"Set {cases.name!r}{', synthetic' if cases.synthetic else ''}: "
            f"{len(cases.cases)} case(s)."
        )
        for variant in variants:
            alias = variant.models.get("extractor", settings.LLM_TASKS["extractor"]["model"])
            self.stdout.write(f"Variant {variant.name}: extractor={alias}.")
        self.stdout.write(
            f"{len(cases.cases)} case(s) x {repeats} repeat(s) x {len(variants)} variant(s): "
            f"{len(cases.cases) * repeats * len(variants)} model call(s)."
        )
        if not options["run"]:
            self.stdout.write("Nothing was sent. Add --run to send it.")
            return
        if gateway_module.get_gateway() is None:
            raise CommandError("No model gateway is configured here.")
        runs = {}
        for variant in variants:
            first = evaluation.read_case(cases.cases[0], variant)
            if first.outcome in SERVICE_FAILURES:
                raise CommandError(
                    f"The first call of {variant.name!r} failed ({first.outcome}): nothing else "
                    "was sent."
                )
            runs[variant.name] = evaluation.read_variant(
                cases.cases, variant, repeats, options["workers"], first
            )
        tables = {
            name: [
                [
                    (case, run) if run.usable else None
                    for case, run in zip(cases.cases, repeat, strict=True)
                ]
                for repeat in read
            ]
            for name, read in runs.items()
        }
        measured = evaluation.measure(
            tables,
            evaluation.READING_METRICS,
            BASELINE,
            draws=options["draws"],
            seed=options["seed"],
        )
        for variant in variants:
            calls = [call for repeat in runs[variant.name] for run in repeat for call in run.calls]
            failed = sum(not run.usable for repeat in runs[variant.name] for run in repeat)
            self.stdout.write(f"\n== {variant.name} ==")
            self.stdout.write(spend_of(calls, failed))
            for label, value in measured[variant.name].items():
                self.stdout.write(describe_metric(label, value, variant.name != BASELINE))
        for variant in variants[1:]:
            open_questions = evaluation.undecided(measured[variant.name], options["max_drop"])
            self.stdout.write(describe_decision(variant.name, open_questions, options["max_drop"]))
