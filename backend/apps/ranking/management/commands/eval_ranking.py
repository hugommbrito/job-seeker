"""`manage.py eval_ranking`: measure the ranking against a frozen set of labels.

    manage.py eval_ranking --set labels-v1.json                 # says what it would send
    manage.py eval_ranking --set labels-v1.json --run           # sends it
    manage.py eval_ranking --set - --run --json < labels-v1.json > run.json
    manage.py eval_ranking --set labels-v1.json --run \\
        --variant small:fit-judge=fit-judge-small --max-drop 0.05

Without `--run` nothing is sent anywhere: the command prints how many calls it would make, to
which aliases, and stops. Every call it does make is a real one, paid for, and none of them is
stored with the app's own calls; the gateway's spend log is where they show.

A `--variant` names a candidate: the same ranking with one or more tasks asked of another
gateway alias. Each is compared with the baseline, which is the app as configured. Comparing
needs `--max-drop`, the largest drop that would still be acceptable, fixed before the run and
printed with the result. The baseline stays unless the interval of every difference excludes a
drop that large (implementation plan, section 5.6).

The output is numbers and ids. Nothing of a posting's text or a person's evidence is printed.
"""

from __future__ import annotations

import json
import sys
from decimal import Decimal
from pathlib import Path
from typing import Any

import pydantic
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError, CommandParser

from apps.geo.index import stop_index
from apps.llm import gateway as gateway_module
from apps.llm.models import EvalOutcome, EvalResult
from apps.llm.pricing import PRICES, model_behind
from apps.ranking import evaluation
from apps.ranking.evaluation import (
    SERVICE_FAILURES,
    Call,
    CaseRun,
    FrozenSet,
    Measured,
    Variant,
)
from apps.ranking.models import Stratum

TASKS = ("extractor", "fit-judge")
BASELINE = "baseline"


def parse_variant(text: str) -> Variant:
    """`name:task=alias,task=alias`."""
    name, _, mapping = text.partition(":")
    models = dict(pair.split("=", 1) for pair in mapping.split(",") if "=" in pair)
    if not name or name == BASELINE or not models or set(models) - set(TASKS):
        raise CommandError(
            f"A variant is name:task=alias, with tasks from {', '.join(TASKS)}; got {text!r}."
        )
    return Variant(name, models)


def _number(value: float | None) -> str:
    return "  n/a" if value is None else f"{value:5.2f}"


def _range(interval: tuple[float, float] | None, signed: bool = False) -> str:
    if interval is None:
        return "[n/a]"
    form = "{:+.2f}" if signed else "{:.2f}"
    return f"[{form.format(interval[0])}, {form.format(interval[1])}]"


def spend(calls: list[Call], failed: int) -> dict[str, Any]:
    costs = [call.cost for call in calls]
    return {
        "calls": len(calls),
        "failed": failed,
        "input_tokens": sum(call.input_tokens for call in calls),
        "output_tokens": sum(call.output_tokens for call in calls),
        "cache_read_tokens": sum(call.cache_read for call in calls),
        # None when a model answered that the price table does not know.
        "estimated_usd": None
        if any(cost is None for cost in costs)
        else str(sum((cost for cost in costs if cost is not None), Decimal(0))),
        "answered_as": sorted({f"{call.task}={call.model}" for call in calls if call.model}),
        # A model the price table does not list is priced as the default one: an overestimate
        # for a cheaper candidate, and said so beside the figure.
        "priced_as_default": sorted(
            {call.model for call in calls if call.model and model_behind(call.model) not in PRICES}
        ),
    }


def spend_of(calls: list[Call], failed: int) -> str:
    """What a variant's calls came to, in two lines. Counts and names only."""
    totals = spend(calls, failed)
    cost = totals["estimated_usd"]
    note = (
        f" ({', '.join(totals['priced_as_default'])} priced as {settings.LLM_PRICED_AS})"
        if totals["priced_as_default"]
        else ""
    )
    return (
        f"{totals['calls']} call(s), {failed} case run(s) failed and left out; "
        f"{totals['input_tokens']} tokens in, {totals['output_tokens']} out, "
        f"{totals['cache_read_tokens']} read from cache; "
        f"estimated {'unknown' if cost is None else '$' + cost}{note}.\n"
        f"Answered as: {', '.join(totals['answered_as']) or 'nothing'}."
    )


def describe_metric(label: str, value: Measured, against_baseline: bool) -> str:
    each = " ".join(_number(part).strip() for part in value.per_repeat)
    line = f"{label:<20} {_number(value.value)}  95% {_range(value.interval)}  repeats {each}"
    if against_baseline:
        difference = "n/a" if value.difference is None else f"{value.difference:+.2f}"
        line += f"  against baseline {difference} {_range(value.difference_interval, True)}"
    return line


def describe_decision(name: str, open_questions: list[str], threshold: float) -> str:
    if open_questions:
        return (
            f"Decision for {name}: keep the baseline. A drop larger than {threshold} cannot be "
            f"excluded on: {', '.join(open_questions)}."
        )
    return (
        f"Decision for {name}: it may replace the baseline. Every interval excludes a drop "
        f"larger than {threshold}."
    )


def record_decisions(
    variants: list[Variant],
    open_questions: dict[str, list[str]],
    max_drop: float,
    cases: int,
    set_name: str,
) -> None:
    """Keep each candidate's decision for each task it was tried on, so that the AI usage page
    can show it beside a change of model. Numbers and names only."""
    for variant in variants:
        undecided = open_questions[variant.name]
        for task, alias in variant.models.items():
            EvalResult.objects.create(
                task=task,
                alias=alias,
                decision=EvalOutcome.KEEP if undecided else EvalOutcome.MAY_REPLACE,
                undecided=undecided,
                max_drop=max_drop,
                cases=cases,
                set_name=set_name[:100],
            )


# A trial takes its cases from these in turn. Ruled out last: a filter decides those with no
# model call, so a trial of them alone costs nothing and says nothing about the cost.
TRIAL_ORDER = (Stratum.JUDGED, Stratum.NOT_JUDGED, Stratum.RULED_OUT)


def trial_cases(cases: list[Any], limit: int) -> list[Any]:
    """`limit` cases taken in turn from each stratum. The set is in posting order, so its first
    cases can all come from one stratum, and three ruled-out cases made a trial of no calls."""
    queues = [[case for case in cases if case.stratum == stratum] for stratum in TRIAL_ORDER]
    chosen: list[Any] = []
    while len(chosen) < limit and any(queues):
        for queue in queues:
            if queue and len(chosen) < limit:
                chosen.append(queue.pop(0))
    return chosen


class Command(BaseCommand):
    help = "Measure the ranking against a frozen set of labels. Sends nothing without --run."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--set", required=True, help="A frozen set's file, or - for stdin.")
        parser.add_argument("--variant", action="append", default=[], help="name:task=alias,...")
        parser.add_argument("--repeats", type=int, default=3)
        parser.add_argument("--k", type=int, default=10, help="How many count as the top.")
        parser.add_argument("--max-drop", type=float, help="Fixed before the run; see above.")
        parser.add_argument(
            "--limit",
            type=int,
            help="N cases only, taken in turn from each stratum, judged first: a trial run.",
        )
        parser.add_argument("--workers", type=int, default=4, help="Calls in flight at once.")
        parser.add_argument("--draws", type=int, default=2000, help="Bootstrap resamples.")
        parser.add_argument("--seed", type=int, default=0)
        parser.add_argument("--json", action="store_true", help="Print the run as one document.")
        parser.add_argument("--run", action="store_true", help="Make the calls. Costs money.")

    def handle(self, *args: Any, **options: Any) -> None:
        frozen = self._read(options["set"])
        cases = trial_cases(frozen.cases, options["limit"]) if options["limit"] else frozen.cases
        variants = [Variant(BASELINE), *map(parse_variant, options["variant"])]
        if len({variant.name for variant in variants}) != len(variants):
            raise CommandError("Two variants share a name.")
        repeats = options["repeats"]
        if repeats < 1 or options["k"] < 1:
            raise CommandError("--repeats and --k start at 1.")
        if len(variants) > 1 and options["max_drop"] is None:
            raise CommandError(
                "Comparing needs --max-drop: the largest drop you would accept, fixed before the "
                "run so that the result cannot move it."
            )

        plan = self._plan(frozen, cases, variants, repeats)
        if not options["run"]:
            self.stdout.write(plan)
            self.stdout.write("Nothing was sent. Add --run to send it.")
            return
        if gateway_module.get_gateway() is None:
            raise CommandError("No model gateway is configured here.")

        world = evaluation.world_of(frozen, stop_index())
        # One case first. A gateway that is down or a key that may not call an alias would fail
        # every call the same way: better found on the first than on the three-hundredth.
        runs = {}
        for variant in variants:
            first = evaluation.run_case(world, cases[0], variant)
            if first.outcome in SERVICE_FAILURES:
                raise CommandError(
                    f"The first call of {variant.name!r} failed ({first.outcome}): nothing else "
                    "was sent. Check the gateway, and that the worker's key may call each alias."
                )
            runs[variant.name] = evaluation.run_variant(
                world, cases, variant, repeats, options["workers"], first
            )
        tables = {name: evaluation.table_of(cases, repeats_) for name, repeats_ in runs.items()}
        measured = evaluation.measure(
            tables,
            evaluation.metrics_for(options["k"]),
            BASELINE,
            draws=options["draws"],
            seed=options["seed"],
        )
        open_questions = {
            variant.name: evaluation.undecided(measured[variant.name], options["max_drop"])
            for variant in variants[1:]
        }
        record_decisions(variants[1:], open_questions, options["max_drop"], len(cases), frozen.name)

        if options["json"]:
            self.stdout.write(
                json.dumps(
                    self._document(
                        frozen, cases, variants, runs, measured, open_questions, options
                    ),
                    indent=1,
                )
            )
            return
        self.stdout.write(plan)
        for variant in variants:
            self._print_variant(variant, cases, runs[variant.name], measured[variant.name])
        for name, labels in open_questions.items():
            self.stdout.write(describe_decision(name, labels, options["max_drop"]))

    def _read(self, source: str) -> FrozenSet:
        try:
            text = sys.stdin.read() if source == "-" else Path(source).read_text()
            if not text.strip():
                # What a redirect leaves when freeze_labels refused: its error went to the
                # terminal, and "Wrong at: ." would send the reader looking at the wrong step.
                raise CommandError(
                    "The set is empty. If freeze_labels wrote it, read the error it printed."
                )
            return FrozenSet.model_validate_json(text)
        except OSError as error:
            raise CommandError(f"Could not read the set: {error.strerror}.") from error
        except pydantic.ValidationError as error:
            # Where it is wrong, never what it holds: the file is somebody's data.
            places = sorted({".".join(str(part) for part in e["loc"]) for e in error.errors()})
            raise CommandError(f"Not a frozen set. Wrong at: {', '.join(places[:8])}.") from error

    def _plan(
        self, frozen: FrozenSet, cases: list[Any], variants: list[Variant], repeats: int
    ) -> str:
        by_stratum = ", ".join(
            f"{stratum} {sum(case.stratum == stratum for case in cases)}"
            for stratum in Stratum.values
        )
        lines = [
            f"Set {frozen.name!r}, frozen {frozen.frozen_at:%Y-%m-%d}"
            f"{', synthetic' if frozen.synthetic else ''}: {len(cases)} case(s) ({by_stratum}).",
        ]
        for variant in variants:
            aliases = ", ".join(
                f"{task}={variant.models.get(task, settings.LLM_TASKS[task]['model'])}"
                for task in TASKS
            )
            lines.append(f"Variant {variant.name}: {aliases}.")
        calls = len(cases) * repeats * len(variants) * len(TASKS)
        lines.append(
            f"{len(cases)} case(s) x {repeats} repeat(s) x {len(variants)} variant(s): at most "
            f"{calls} model call(s). A case a filter rules out makes none."
        )
        return "\n".join(lines)

    def _spend(self, repeats: list[list[CaseRun]]) -> dict[str, Any]:
        calls = [call for repeat in repeats for run in repeat for call in run.calls]
        return spend(calls, sum(not run.usable for repeat in repeats for run in repeat))

    def _print_variant(
        self,
        variant: Variant,
        cases: list[Any],
        repeats: list[list[CaseRun]],
        measured: dict[str, Measured],
    ) -> None:
        calls = [call for repeat in repeats for run in repeat for call in run.calls]
        failed = sum(not run.usable for repeat in repeats for run in repeat)
        self.stdout.write(f"\n== {variant.name} ==")
        self.stdout.write(spend_of(calls, failed))
        for label, value in measured.items():
            self.stdout.write(describe_metric(label, value, variant.name != BASELINE))
        lost, good = evaluation.good_ruled_out(cases, repeats[0])
        self.stdout.write(f"Rated 4 or 5 and ruled out by a filter: {lost} of {good}.")

    def _document(
        self,
        frozen: FrozenSet,
        cases: list[Any],
        variants: list[Variant],
        runs: dict[str, list[list[CaseRun]]],
        measured: dict[str, dict[str, Measured]],
        open_questions: dict[str, list[str]],
        options: dict[str, Any],
    ) -> dict[str, Any]:
        """The whole run, for keeping. Ids, labels and numbers: no posting text, no evidence."""
        return {
            "set": {
                "name": frozen.name,
                "frozen_at": frozen.frozen_at.isoformat(),
                "synthetic": frozen.synthetic,
                "cases": len(cases),
            },
            "options": {
                name: options[name] for name in ("repeats", "k", "max_drop", "draws", "seed")
            },
            "variants": {
                variant.name: {
                    "models": variant.models,
                    "spend": self._spend(runs[variant.name]),
                    "metrics": {
                        label: {
                            "value": value.value,
                            "interval": value.interval,
                            "per_repeat": value.per_repeat,
                            "difference": value.difference,
                            "difference_interval": value.difference_interval,
                        }
                        for label, value in measured[variant.name].items()
                    },
                    "undecided_on": open_questions.get(variant.name),
                }
                for variant in variants
            },
            "rows": [
                {
                    "variant": variant.name,
                    "repeat": index,
                    "posting_id": run.posting_id,
                    "stratum": case.stratum,
                    "fit": case.fit,
                    "outcome": run.outcome,
                    "score": run.score,
                    "components": run.components,
                    "must_haves": [
                        {
                            "label": label.verdict,
                            "system": evaluation.system_verdict(run, label.quote),
                        }
                        for label in case.must_haves
                    ],
                    "calls": [
                        {
                            "task": call.task,
                            "outcome": call.outcome,
                            "model": call.model,
                            "input_tokens": call.input_tokens,
                            "output_tokens": call.output_tokens,
                            "latency_ms": call.latency_ms,
                        }
                        for call in run.calls
                    ],
                }
                for variant in variants
                for index, repeat in enumerate(runs[variant.name])
                for case, run in zip(cases, repeat, strict=True)
            ],
        }
