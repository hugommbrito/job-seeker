"""Calibration: the frozen set, a run built from the ranking's own steps, and the numbers."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from apps.companies.models import CompanyOffice
from apps.geo.index import stop_index
from apps.llm import gateway as gateway_module
from apps.llm.gateway import GatewayResult, Usage
from apps.llm.models import CallOutcome, EvalResult, LlmCall
from apps.profiles.models import Profile, Watch
from apps.ranking import evaluation
from apps.ranking.evaluation import CaseRun, FrozenSet, Variant
from apps.ranking.extraction import Extracted, Requirement
from apps.ranking.judging import FitVerdict, RequirementVerdict
from apps.ranking.models import GoldenLabel
from apps.tenancy.context import tenant_context
from tests.fakes import FakeGateway
from tests.ranking_fixtures import TEXT, extracted, make_posting, rank_and_judge, score_of

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("no_waiting")]

SETS = Path(__file__).resolve().parents[2] / "evals"
SYNTHETIC = SETS / "ranking" / "synthetic-v1.json"
BASELINE = Variant("baseline")
SQL = "3+ years of SQL"


@pytest.fixture
def frozen() -> FrozenSet:
    return FrozenSet.model_validate_json(SYNTHETIC.read_text())


def oracle(frozen: FrozenSet, judge=lambda label: label.verdict, fail_on=()) -> FakeGateway:
    """A gateway that reads each posting exactly as it was labelled, and judges it with
    ``judge``. The best any model could do with ``judge`` left alone."""

    def case_of(request):
        return next(c for c in frozen.cases if c.posting.description_text in request.content)

    def answer(request):
        case = case_of(request)
        if case.posting.id in fail_on:
            return GatewayResult(CallOutcome.REFUSED, error="refusal")
        if request.output is Extracted:
            output = extracted(
                requirements=[
                    Requirement(quote=m.quote, importance="must", category="skill", hands_on=False)
                    for m in case.must_haves
                ],
                stack=[], years_required=None, years_quote="", languages=[], languages_quote="",
                salary_min=None, salary_max=None, salary_currency=None, salary_period="unknown",
                salary_quote="", existing_vacancy="unknown", existing_vacancy_quote="",
            )  # fmt: skip
        else:
            output = FitVerdict(
                requirements=[
                    RequirementVerdict(
                        requirement_id=f"r{number}",
                        verdict=judge(label),
                        bullet_ids=[] if judge(label) == "missing" else [1],
                        quote=label.quote,
                    )
                    for number, label in enumerate(case.must_haves, start=1)
                ],
                seniority="unknown",
                seniority_quote="",
                role="unknown",
                role_quote="",
                risks=[],
            )
        return GatewayResult(
            CallOutcome.OK, output=output, model="claude-opus-5-5", usage=Usage(900, 300)
        )

    return FakeGateway(answer=answer)


@pytest.fixture
def use(monkeypatch):
    def install(fake):
        monkeypatch.setattr(gateway_module, "get_gateway", lambda: fake)
        return fake

    return install


def _measured(frozen, runs_by_variant, **options):
    tables = {
        name: evaluation.table_of(frozen.cases, repeats)
        for name, repeats in runs_by_variant.items()
    }
    return evaluation.measure(tables, evaluation.metrics_for(3), "baseline", **options)


# --- The sets kept in the repository


def test_every_set_in_the_repository_is_valid_and_made_up():
    files = sorted((SETS / "ranking").glob("*.json"))
    assert files, "no synthetic set to try the evaluation on"
    for file in files:
        frozen = FrozenSet.model_validate_json(file.read_text())
        assert frozen.synthetic, f"{file.name}: a real person's set does not belong in git"
        assert frozen.person.home is None
        assert {case.stratum for case in frozen.cases} == {"ruled_out", "not_judged", "judged"}
        for case in frozen.cases:
            for label in case.must_haves:
                assert label.quote in case.posting.description_text, label.quote


# --- The numbers, on rows small enough to check by hand


def _row(posting_id, fit, score, labelled=(), verdicts=None, outcome=None):
    case = evaluation.FrozenCase.model_validate(
        {
            "posting": {
                "id": posting_id,
                "title": "A posting",
                "description_text": "Its text.",
                "posted_at": "2026-11-20T15:00:00Z",
            },
            "fit": fit,
            "stratum": "judged",
            "must_haves": [{"quote": quote, "verdict": verdict} for quote, verdict in labelled],
        }
    )
    outcome = outcome or ("judged" if score is not None else "ruled_out")
    return case, CaseRun(posting_id, outcome, score=score, verdicts=verdicts or {})


def test_precision_counts_what_the_person_would_have_wanted_among_the_first_shown():
    rows = [_row(1, 5, 90.0), _row(2, 2, 80.0), _row(3, 4, 70.0), _row(4, 5, None)]
    assert evaluation.precision_at(2)(rows) == 0.5
    # One ruled out is never shown, however good: it cannot fill a place at the top.
    assert evaluation.precision_at(10)(rows) == pytest.approx(2 / 3)
    assert evaluation.precision_at(3)([_row(4, 5, None)]) is None


def test_rank_correlation_puts_what_was_ruled_out_below_everything_scored():
    in_order = [_row(1, 5, 90.0), _row(2, 4, 80.0), _row(3, 2, 70.0), _row(4, 1, None)]
    assert evaluation.rank_correlation(in_order) == pytest.approx(1.0)
    reversed_ = [_row(1, 1, 90.0), _row(2, 2, 80.0), _row(3, 4, 70.0), _row(4, 5, None)]
    assert evaluation.rank_correlation(reversed_) == pytest.approx(-1.0)
    assert evaluation._ranks([10, 20, 20, 30]) == [1, 2.5, 2.5, 4]
    # Nothing to correlate with when every label is the same.
    assert (
        evaluation.rank_correlation([_row(1, 3, 90.0), _row(2, 3, 80.0), _row(3, 3, 70.0)]) is None
    )


def test_must_haves_are_compared_word_for_word_and_an_over_claim_is_counted_apart():
    labelled = [("SQL reporting", "met"), ("Power BI", "partial"), ("Kubernetes", "missing")]
    rows = [
        _row(
            1, 4, 80.0, labelled,
            # The reading quoted one a little longer, and did not find another at all.
            {"sql reporting": "met", "power bi dashboards": "met", "aws": "met"},
        ),
        _row(2, 2, 60.0, [("Python", "missing")], {"python": "unknown"}),
        # Never judged: its labels are not held against anything.
        _row(3, 5, None, [("SQL", "met")]),
    ]  # fmt: skip
    assert evaluation.must_have_agreement(rows) == pytest.approx(1 / 3)
    # Only "partial" called "met" says more than the person did. "Unknown" claims nothing.
    assert evaluation.over_claimed(rows) == pytest.approx(1 / 3)
    assert evaluation.must_have_agreement([_row(3, 5, None, [("SQL", "met")])]) is None


# --- A run


def test_a_run_goes_through_the_filters_the_reading_and_the_judge(frozen, use):
    fake = use(oracle(frozen))
    world = evaluation.world_of(frozen, None)
    runs = [evaluation.run_case(world, case, BASELINE) for case in frozen.cases]
    by_stratum = {
        stratum: {
            run.outcome
            for case, run in zip(frozen.cases, runs, strict=True)
            if case.stratum == stratum
        }
        for stratum in ("judged", "not_judged", "ruled_out")
    }
    # A labelled posting is judged whether or not its turn had come in the app.
    assert by_stratum == {
        "judged": {"judged"},
        "not_judged": {"judged"},
        "ruled_out": {"ruled_out"},
    }
    # What a filter rules out costs nothing, and the rest cost one reading and one verdict.
    assert len(fake.requests) == 16
    assert all(not run.calls for run in runs if run.outcome == "ruled_out")
    assert all(0 <= run.score <= 100 for run in runs if run.outcome == "judged")
    assert LlmCall.objects.count() == 0, "an evaluation's calls are not the app's"

    measured = _measured(frozen, {"baseline": [runs]}, draws=200)["baseline"]
    assert measured["must-have agreement"].value == 1.0
    assert measured["over-claimed"].value == 0.0
    low, high = measured["rank correlation"].interval
    assert -1 <= low <= measured["rank correlation"].value <= high <= 1
    assert evaluation.good_ruled_out(frozen.cases, runs) == (1, 4)


def test_a_judge_that_finds_nothing_agrees_only_where_nothing_was_there(frozen, use):
    use(oracle(frozen, judge=lambda _label: "missing"))
    repeats = evaluation.run_variant(
        evaluation.world_of(frozen, None), frozen.cases, BASELINE, 1, 2
    )
    measured = _measured(frozen, {"baseline": repeats}, draws=50)["baseline"]
    # Two of the ten labelled must-haves are "missing".
    assert measured["must-have agreement"].value == pytest.approx(0.2)
    assert measured["over-claimed"].value == 0.0


def test_a_judge_that_grants_everything_is_caught_over_claiming(frozen, use):
    use(oracle(frozen, judge=lambda _label: "met"))
    repeats = evaluation.run_variant(
        evaluation.world_of(frozen, None), frozen.cases, BASELINE, 1, 2
    )
    measured = _measured(frozen, {"baseline": repeats}, draws=50)["baseline"]
    # Four labels are below "met": two partial, two missing.
    assert measured["over-claimed"].value == pytest.approx(0.4)


def test_a_failed_call_is_left_out_and_never_scored_as_zero(frozen, use):
    use(oracle(frozen, fail_on={1}))
    repeats = evaluation.run_variant(
        evaluation.world_of(frozen, None), frozen.cases, BASELINE, 2, 2
    )
    failed = [run for run in repeats[0] if not run.usable]
    assert [(run.posting_id, run.outcome, run.score) for run in failed] == [(1, "refused", None)]
    table = evaluation.table_of(frozen.cases, repeats)
    assert table[0][0] is None
    assert table[1][0] is None
    measured = _measured(frozen, {"baseline": repeats}, draws=50)["baseline"]
    # The posting that failed takes no part: the other eight labels all agree.
    assert measured["must-have agreement"].value == 1.0


def test_the_same_run_measures_the_same_and_a_variant_differs_from_itself_by_nothing(
    frozen,
    use,
):
    use(oracle(frozen))
    world = evaluation.world_of(frozen, None)
    repeats = evaluation.run_variant(world, frozen.cases, BASELINE, 3, 4)
    assert repeats[0] == repeats[1] == repeats[2], "the same answers give the same scores"
    runs = {"baseline": repeats, "same": repeats}
    first, second = (
        _measured(frozen, runs, draws=300, seed=7),
        _measured(frozen, runs, draws=300, seed=7),
    )
    assert first == second
    for value in first["same"].values():
        assert value.difference in (0.0, None)
        assert value.difference_interval in ((0.0, 0.0), None)
    assert evaluation.undecided(first["same"], max_drop=0.05) == []


def test_the_baseline_stays_unless_a_drop_that_large_is_excluded(frozen, use):
    world = evaluation.world_of(frozen, None)
    use(oracle(frozen))
    good = evaluation.run_variant(world, frozen.cases, BASELINE, 2, 2)
    use(oracle(frozen, judge=lambda _label: "missing"))
    worse = evaluation.run_variant(world, frozen.cases, Variant("small"), 2, 2)
    measured = _measured(frozen, {"baseline": good, "small": worse}, draws=300)
    agreement = measured["small"]["must-have agreement"]
    assert agreement.difference == pytest.approx(-0.8)
    assert agreement.difference_interval[1] < 0, "worse on every resample"
    assert "must-have agreement" in evaluation.undecided(measured["small"], max_drop=0.05)
    # The other way round, nothing got worse by more than the threshold.
    other = _measured(frozen, {"baseline": worse, "small": good}, draws=300)
    assert "must-have agreement" not in evaluation.undecided(other["small"], max_drop=0.05)


# --- Freezing, and the app's own score


def test_a_frozen_case_scores_exactly_as_the_app_scored_it(person, company, gateway):
    with tenant_context(person.pk):
        Profile.objects.create(
            home_latitude=43.6452,
            home_longitude=-79.3806,
            hard={"salary_floor": {"amount": "60000"}},
            soft={"salary_target": {"amount": "90000"}, "preferred_domains": ["payments"]},
        )
        # The field is named only by the person's own tag, and the person leans toward it.
        Watch.objects.update(focus="more", tags=["payments"])
    CompanyOffice.objects.create(
        company=company, address="200 Example Avenue", city="Toronto",
        latitude=43.7001, longitude=-79.4163, geocode_source="manual",
    )  # fmt: skip
    postings = [
        make_posting(company),
        make_posting(company, text=TEXT + "\nThree days in the office.", workplace_type="hybrid"),
    ]
    rank_and_judge(person)
    with tenant_context(person.pk):
        for posting in postings:
            GoldenLabel.objects.create(
                posting=posting, fit=4, stratum="judged",
                requirements=[{"requirement_id": "r1", "quote": SQL, "verdict": "met"}],
            )  # fmt: skip

    kept = evaluation.freeze(person.pk, "t1", "CAD", with_home=True)
    # Through the file and back, as it will be used.
    frozen = FrozenSet.model_validate_json(kept.model_dump_json())
    world = evaluation.world_of(frozen, stop_index())
    for case, posting in zip(frozen.cases, postings, strict=True):
        run = evaluation.run_case(world, case, BASELINE)
        stored = score_of(person, posting)
        assert (run.outcome, run.score, run.components) == (
            "judged",
            stored.score,
            stored.components,
        )
        # The hybrid one's commute is scored from home and office; a remote one has none.
        remote = posting.workplace_type == "remote"
        assert (run.components["commuteDistance"] is None) is remote
        assert (run.components["domainMatch"], run.components["companyFocus"]) == (1.0, 1.0)
        assert run.verdicts["3+ years of sql"] == "met"
        # The supervised evidence did not pass for hands-on work, here as in the app.
        assert run.verdicts["hands-on experience building dashboards in power bi"] == "partial"
    assert [posting.workplace_type for posting in postings] == ["remote", "hybrid"]
    assert frozen.cases[1].posting.office == (43.7001, -79.4163)

    # Asked for nothing, the set says nothing of where the person lives.
    plain = evaluation.freeze(person.pk, "t1", "CAD")
    assert plain.person.home is None
    assert "43.6452" not in plain.model_dump_json()


def test_freezing_needs_labels_and_reads_only(person, company, gateway, capsys):
    posting = make_posting(company)
    rank_and_judge(person)
    with pytest.raises(CommandError, match="no labels yet"):
        call_command("freeze_labels", user_id=person.pk, name="v1")
    with tenant_context(person.pk):
        GoldenLabel.objects.create(posting=posting, fit=3, stratum="judged")
    out = io.StringIO()
    call_command("freeze_labels", user_id=person.pk, name="v1", stdout=out)
    frozen = FrozenSet.model_validate_json(out.getvalue())
    assert (frozen.name, len(frozen.cases), frozen.synthetic) == ("v1", 1, False)
    assert (
        frozen.person.tracks[0].evidence[0].bullets[0].text
        == "Wrote the monthly margin report in SQL"
    )
    with pytest.raises(CommandError, match="No such user"):
        call_command("freeze_labels", user_id=0, name="v1")
    # A member's instance has no owner to mean.
    with pytest.raises(CommandError, match="exactly one owner"):
        call_command("freeze_labels", owner=True, name="v1")


# --- The command


def _eval(*args, **options):
    out = io.StringIO()
    call_command("eval_ranking", *args, set=str(SYNTHETIC), stdout=out, **options)
    return out.getvalue()


def test_nothing_is_sent_until_it_is_asked_for(frozen, use):
    fake = use(oracle(frozen))
    said = _eval(variant=["small:fit-judge=fit-judge-small"], max_drop=0.05)
    assert "Set 'synthetic-v1', frozen 2026-11-29, synthetic: 12 case(s)" in said
    assert "Variant small: extractor=extractor, fit-judge=fit-judge-small." in said
    assert "at most 144 model call(s)" in said
    assert "Nothing was sent. Add --run to send it." in said
    assert fake.requests == []


def test_the_run_prints_its_numbers_with_their_intervals_and_a_decision(frozen, use):
    fake = use(oracle(frozen))
    said = _eval(
        run=True, repeats=2, k=3, draws=200, variant=["small:fit-judge=fit-judge-small"],
        max_drop=0.05,
    )  # fmt: skip
    assert "== baseline ==" in said
    assert "== small ==" in said
    for label in ("precision@3", "rank correlation", "must-have agreement", "over-claimed"):
        assert label in said
    assert "must-have agreement   1.00  95% [1.00, 1.00]  repeats 1.00 1.00" in said
    assert "against baseline +0.00 [+0.00, +0.00]" in said
    assert "Rated 4 or 5 and ruled out by a filter: 1 of 4." in said
    assert "Answered as: extractor=claude-opus-5-5, fit-judge=claude-opus-5-5." in said
    assert "Decision for small: it may replace the baseline." in said
    # Kept for the AI usage page, to show beside a change of model: numbers and names only.
    (kept,) = EvalResult.objects.all()
    assert (kept.task, kept.alias, kept.decision, kept.undecided, kept.max_drop) == (
        "fit-judge",
        "fit-judge-small",
        "may_replace",
        [],
        0.05,
    )
    # The candidate's judge was asked under its own alias, and the reading under the app's.
    asked = {request.model for request in fake.requests}
    assert asked == {"extractor", "fit-judge", "fit-judge-small"}
    # Numbers and ids only.
    assert "Example Bank" not in said
    assert "Advanced SQL" not in said


def test_the_whole_run_can_be_kept_as_one_document_without_anyones_text(frozen, use):
    fake = use(oracle(frozen, fail_on={3}))
    document = json.loads(_eval(run=True, repeats=1, draws=50, json=True))
    assert document["set"] == {
        "name": "synthetic-v1",
        "frozen_at": "2026-11-29T12:00:00+00:00",
        "synthetic": True,
        "cases": 12,
    }
    baseline = document["variants"]["baseline"]
    assert baseline["spend"]["failed"] == 1
    # Every call that was made is in the count, the first trial case included, once.
    assert baseline["spend"]["calls"] == len(fake.requests) == 15
    assert float(baseline["spend"]["estimated_usd"]) > 0
    assert set(baseline["metrics"]) == {
        "precision@10", "rank correlation", "must-have agreement", "over-claimed",
    }  # fmt: skip
    rows = {row["posting_id"]: row for row in document["rows"]}
    assert (rows[3]["outcome"], rows[3]["score"]) == ("refused", None)
    assert rows[1]["must_haves"] == [{"label": "met", "system": "met"}] * 2
    assert rows[9]["calls"] == []
    text = json.dumps(document)
    assert "Example Bank" not in text
    assert "Advanced SQL" not in text
    assert "margin report" not in text


def test_a_comparison_needs_its_threshold_first_and_a_dead_gateway_stops_at_one_call(
    frozen,
    use,
    monkeypatch,
    tmp_path,
):
    with pytest.raises(CommandError, match="fixed before the"):
        _eval(variant=["small:fit-judge=fit-judge-small"])
    for wrong in ("small", "baseline:fit-judge=x", "small:writer=x"):
        with pytest.raises(CommandError, match="A variant is name:task=alias"):
            _eval(variant=[wrong], max_drop=0.05)

    down = use(FakeGateway(answer=lambda _request: GatewayResult(CallOutcome.ERROR, error="x")))
    with pytest.raises(CommandError, match="The first call of 'baseline' failed"):
        _eval(run=True)
    assert len(down.requests) == 1

    monkeypatch.setattr(gateway_module, "get_gateway", lambda: None)
    with pytest.raises(CommandError, match="No model gateway"):
        _eval(run=True)

    broken = tmp_path / "set.json"
    broken.write_text(json.dumps({"format": 1, "name": "x", "cases": []}))
    out = io.StringIO()
    with pytest.raises(CommandError, match="Not a frozen set") as refused:
        call_command("eval_ranking", set=str(broken), stdout=out)
    assert "cases" in str(refused.value)
    assert "person" in str(refused.value)


def test_an_empty_set_says_so(tmp_path):
    # A redirect from a freeze_labels that refused leaves an empty file behind.
    empty = tmp_path / "labels.json"
    empty.write_text("")
    with pytest.raises(CommandError, match="The set is empty"):
        call_command("eval_ranking", set=str(empty), stdout=io.StringIO())


def test_a_trial_takes_cases_from_each_stratum_judged_first():
    from apps.ranking.management.commands.eval_ranking import trial_cases

    frozen = FrozenSet.model_validate_json(
        (SETS / "ranking" / "synthetic-v1.json").read_text()
    ).cases
    # In posting order the set could open with ruled-out cases only: a trial of no calls.
    ruled_out_first = sorted(frozen, key=lambda case: case.stratum != "ruled_out")
    picked = trial_cases(ruled_out_first, 3)
    assert [case.stratum for case in picked] == ["judged", "not_judged", "ruled_out"]
    assert len(trial_cases(ruled_out_first, 100)) == len(frozen)
    only_ruled_out = [case for case in frozen if case.stratum == "ruled_out"]
    assert len(trial_cases(only_ruled_out, 3)) == 3


# --- The reading on its own

READING = SETS / "extraction" / "synthetic-v1.json"


def _reading_row(expected, data):
    case = evaluation.ReadingCase(id="e", title="A posting", text="Its text.", expected=expected)
    return case, evaluation.Reading("e", "read", data)


def _read(**changes):
    return {
        "requirements": [], "years_required": None, "seniority": "unknown", "languages": [],
        "onsite_days_per_week": None, "salary_min": None, "salary_max": None,
        "ai_screening": "unknown", "existing_vacancy": "unknown", "issues": [], **changes,
    }  # fmt: skip


def test_every_reading_set_in_the_repository_is_valid_and_made_up():
    for file in sorted((SETS / "extraction").glob("*.json")):
        cases = evaluation.ReadingSet.model_validate_json(file.read_text())
        assert cases.synthetic
        for case in cases.cases:
            for quote in case.expected.must + case.expected.nice:
                assert quote in case.text, quote


def test_a_reading_is_held_to_the_facts_and_to_each_requirements_weight():
    expected = evaluation.ExpectedFacts(
        must=["Advanced SQL"], nice=["Tableau"], years_required=5, salary=(90000, 100000)
    )
    requirements = [
        {"quote": "advanced SQL on a warehouse", "importance": "must"},
        # Found, and given the wrong weight: not found as what it is.
        {"quote": "Tableau", "importance": "must"},
    ]
    rows = [
        _reading_row(
            expected,
            _read(requirements=requirements, years_required=5, salary_min=90000, salary_max=100000),
        ),
        _reading_row(evaluation.ExpectedFacts(), _read(seniority="senior", issues=["seniority"])),
    ]
    assert evaluation.requirements_found(rows) == 0.5
    # All eight right on the first, seven of eight on the second.
    assert evaluation.facts_right(rows) == pytest.approx((1 + 7 / 8) / 2)
    assert evaluation.not_in_the_posting(rows) == 0.5


def test_the_reading_evaluation_plans_first_and_then_prints_its_numbers(use):
    cases = evaluation.ReadingSet.model_validate_json(READING.read_text())

    def answer(request):
        case = next(c for c in cases.cases if c.text in request.content)
        expected = case.expected
        wanted = [("must", q) for q in expected.must] + [("nice", q) for q in expected.nice]
        output = extracted(
            requirements=[
                Requirement(quote=q, importance=weight, category="other", hands_on=False)
                for weight, q in wanted
            ],
            stack=[], years_required=None, years_quote="", languages=[], languages_quote="",
            salary_min=None, salary_max=None, salary_currency=None, salary_period="unknown",
            salary_quote="", existing_vacancy="unknown", existing_vacancy_quote="",
        )  # fmt: skip
        return GatewayResult(
            CallOutcome.OK, output=output, model="claude-opus-5-5", usage=Usage(700, 200)
        )

    fake = use(FakeGateway(answer=answer))
    out = io.StringIO()
    call_command("eval_extraction", set=str(READING), stdout=out)
    assert "9 case(s) x 3 repeat(s) x 1 variant(s): 27 model call(s)." in out.getvalue()
    assert "Nothing was sent." in out.getvalue()
    assert fake.requests == []

    out = io.StringIO()
    call_command(
        "eval_extraction", set=str(READING), run=True, repeats=1, draws=100, stdout=out,
        variant=["other:extractor=extractor-small"], max_drop=0.1,
    )  # fmt: skip
    said = out.getvalue()
    assert "requirements found    1.00  95% [1.00, 1.00]" in said
    assert "not in the posting    0.00" in said
    assert "facts right" in said
    assert "Decision for other: it may replace the baseline." in said
    assert {request.model for request in fake.requests} == {"extractor", "extractor-small"}
    with pytest.raises(CommandError, match="Only the extractor"):
        call_command("eval_extraction", set=str(READING), variant=["x:fit-judge=y"], max_drop=0.1)


def test_a_candidate_answered_under_its_alias_is_priced_as_the_model_behind_it():
    # The gateway answers with the alias it was asked for, not the model's id.
    from apps.ranking.management.commands.eval_ranking import spend

    call = evaluation.Call(
        task="fit-judge",
        outcome=CallOutcome.OK,
        model="candidate-sonnet",
        input_tokens=1_000_000,
        output_tokens=100_000,
        cache_write=0,
        cache_read=0,
        latency_ms=5,
    )
    totals = spend([call], failed=0)
    assert totals["estimated_usd"] == "3.000000"
    assert totals["priced_as_default"] == []
    assert spend([evaluation.Call(**{**vars(call), "model": "unknown-model"})], 0)[
        "priced_as_default"
    ] == ["unknown-model"]
