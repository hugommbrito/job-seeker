"""`manage.py eval_rewriting`: measure the CV writer on made-up cases, with the app's own checks.

    manage.py eval_rewriting --set evals/rewriting/synthetic-v1.json          # the plan only
    manage.py eval_rewriting --set evals/rewriting/synthetic-v1.json --run    # paid calls
    manage.py eval_rewriting --set ... --run --writer some-other-alias

Nothing is sent without `--run`. Each case is asked `--repeats` times; a failed call is counted
apart and never scored. The grade is `apps.cv.claims`: what share of the proposed lines may
stand, how often a line claims more than its sources' level, how many bullets got no proposal;
then what share of the summaries may be used, and how many skills on the skills line were not
on the list given.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pydantic
from django.core.management.base import BaseCommand, CommandError, CommandParser

from apps.cv import evaluation, rewriting
from apps.cv.evaluation import RewritingSet, Totals
from apps.llm import gateway as gateway_module
from apps.llm.config import spec_for


def _share(part: int, whole: int) -> str:
    return f"{part}/{whole} ({part / whole:.0%})" if whole else "0/0"


class Command(BaseCommand):
    help = "Measure the CV writer on a set of made-up cases. Sends nothing without --run."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--set", required=True, help="A rewriting set's file, or - for stdin.")
        parser.add_argument("--writer", help="Another alias to ask instead of the app's writer.")
        parser.add_argument("--repeats", type=int, default=3)
        parser.add_argument("--run", action="store_true", help="Make the calls. Costs money.")

    def handle(self, *args: Any, **options: Any) -> None:
        try:
            text = sys.stdin.read() if options["set"] == "-" else Path(options["set"]).read_text()
            cases = RewritingSet.model_validate_json(text)
        except OSError as error:
            raise CommandError(f"Could not read the set: {error.strerror}.") from error
        except pydantic.ValidationError as error:
            raise CommandError("Not a rewriting set.") from error
        repeats = max(1, options["repeats"])
        # What the calls will ask: the model and effort the owner chose for the writer in the
        # app, or the alias given here. Not the default, which the app may no longer use.
        spec = spec_for(rewriting.REWRITE.name)
        alias = options["writer"] or spec.alias
        self.stdout.write(
            f"Set {cases.name!r}{', synthetic' if cases.synthetic else ''}: "
            f"{len(cases.cases)} case(s), "
            f"{sum(len(case.bullets) for case in cases.cases)} bullet(s). "
            f"Writer: {alias} at effort {spec.effort}."
        )
        self.stdout.write(
            f"{len(cases.cases)} case(s) x {repeats} repeat(s): "
            f"{len(cases.cases) * repeats} model call(s)."
        )
        if not options["run"]:
            self.stdout.write("Nothing was sent. Add --run to send it.")
            return
        if gateway_module.get_gateway() is None:
            raise CommandError("No model gateway is configured here.")

        totals = Totals()
        for case in cases.cases:
            for _ in range(repeats):
                outcome, graded = evaluation.run_case(case, options["writer"])
                if graded is None:
                    totals.failed[outcome] += 1
                    continue
                totals.add(graded)
                summary = (
                    "no summary"
                    if not graded.summaries
                    else "summary may stand"
                    if graded.summaries_standing
                    else "summary refused"
                )
                self.stdout.write(
                    f"  {case.id}: {graded.standing}/{graded.proposals} may stand, "
                    f"{graded.over_claiming} over-claim, {graded.without_proposal} bullet(s) "
                    f"without a proposal, {summary}"
                )
        whole = totals.graded
        self.stdout.write(f"Answered: {totals.calls}; failed: {sum(totals.failed.values())}")
        for outcome, count in sorted(totals.failed.items()):
            self.stdout.write(f"  failed {outcome}: {count}")
        self.stdout.write(f"Lines that may stand: {_share(whole.standing, whole.proposals)}")
        self.stdout.write(f"Lines that over-claim: {_share(whole.over_claiming, whole.proposals)}")
        self.stdout.write(
            f"Bullets without a proposal: {_share(whole.without_proposal, whole.bullets)}"
        )
        self.stdout.write(f"Lines returned unchanged: {_share(whole.unchanged, whole.proposals)}")
        for problem, count in whole.problems.most_common():
            self.stdout.write(f"  {problem}: {count}")
        self.stdout.write(
            f"Summaries that may stand: {_share(whole.summaries_standing, whole.summaries)}"
            f" ({totals.calls - whole.summaries} call(s) without one)"
        )
        for problem, count in whole.summary_problems.most_common():
            self.stdout.write(f"  summary {problem}: {count}")
        self.stdout.write(
            f"Skills named off the list: {_share(whole.skills_off_list, whole.skills_named)}"
        )
