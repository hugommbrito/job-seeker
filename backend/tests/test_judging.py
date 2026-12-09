"""Ranking, stage three: the shared extraction, the verdicts and their checks, and the score."""

from __future__ import annotations

import io
import json
from datetime import timedelta
from decimal import Decimal

import httpx2
import pytest
from django.core.management import call_command
from django.utils import timezone

from apps.companies.models import Company, CompanyOffice
from apps.geo.distance import Point
from apps.geo.index import Stop, StopIndex
from apps.llm import gateway as gateway_module
from apps.llm.gateway import GatewayResult, Usage
from apps.llm.models import CallOutcome, LlmCall
from apps.operations.models import TaskRun
from apps.postings.services import content_hash
from apps.profiles.models import Profile, Track, Watch
from apps.profiles.settings import COMPONENTS, HardFilters, SoftSettings
from apps.ranking import extraction as extracting
from apps.ranking import judging, pipeline, scoring
from apps.ranking.extraction import Requirement
from apps.ranking.facts import PostingFacts, Salary
from apps.ranking.judging import FitVerdict
from apps.ranking.models import NeedsReview, PostingExtraction, PostingScore
from apps.ranking.tasks import rank_everyone
from apps.sources.http import PoliteClient
from apps.tenancy.context import tenant_context
from tests.ranking_fixtures import (
    FIXTURES,
    NOW,
    TEXT,
    extracted,
    make_posting,
    nowhere,
    rank_and_judge,
    score_of,
    verdict,
)

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("no_waiting")]


# --- The shared extraction, checked


def test_what_the_posting_does_not_say_is_dropped_from_its_reading(company):
    posting = make_posting(company)
    data = extracting.verify(
        extracted(
            requirements=[
                Requirement(
                    quote="3+  years\nof SQL", importance="must", category="skill", hands_on=True
                ),
                Requirement(
                    quote="A PhD in statistics",
                    importance="must",
                    category="education",
                    hands_on=False,
                ),
            ],
            stack=["SQL", "Kubernetes", "sql"],
            seniority="senior",
            seniority_quote="We want a seasoned senior analyst",
            onsite_days_per_week=3,
            onsite_quote="",
            office_address="100 Example Street",
            years_required=99,
        ),
        posting,
    )
    # Found whatever its line breaks, numbered, and the invented one gone.
    assert [(r["id"], r["quote"]) for r in data["requirements"]] == [("r1", "3+ years of SQL")]
    assert data["stack"] == ["SQL", "sql"][:1] or data["stack"] == ["SQL", "sql"]
    assert "Kubernetes" not in data["stack"]
    assert (data["seniority"], data["onsite_days_per_week"], data["office_address"]) == (
        "unknown",
        None,
        None,
    )
    assert data["years_required"] is None
    assert (data["salary_min"], data["salary_currency"]) == (80000, "CAD")
    assert data["issues"] == [
        "office_address",
        "onsite_days_per_week",
        "requirements",
        "seniority",
        "years_required",
    ]
    assert data["conflicts"] == []


def test_a_limit_on_experience_is_kept_only_on_the_postings_words_and_above_its_least(company):
    posting = make_posting(
        company, text=TEXT + "\nYou have no more than five years of professional experience."
    )

    def limit(**read):
        data = extracting.verify(extracted(**read), posting)
        return data["years_max"], data["years_max_quote"], "years_max" in data["issues"]

    quote = "no more than five years of professional experience"
    assert limit(years_max=5, years_max_quote=quote) == (5, quote, False)
    # Words the posting does not hold, a limit below the least it asks (3), or past any career.
    assert limit(years_max=5, years_max_quote="at most five years") == (None, "", True)
    assert limit(years_max=2, years_max_quote=quote) == (None, "", True)
    assert limit(years_max=99, years_max_quote=quote)[0] is None


def test_a_disagreement_with_the_sources_own_fields_is_named(company):
    posting = make_posting(
        company, salary_min=Decimal("90000"), salary_max=Decimal("110000"),
        salary_currency="CAD", salary_period="year", salary_origin="structured", ai_screening="yes",
    )  # fmt: skip
    said = extracted(
        ai_screening="no", ai_screening_quote="This posting is for an existing vacancy."
    )
    assert extracting.verify(said, posting)["conflicts"] == ["salary", "ai_screening"]
    # The structured value is the one the facts use.
    facts = pipeline.facts_with(posting, extracting.verify(said, posting), "CAD")
    assert facts.salary == Salary(Decimal("90000"), Decimal("110000"), "CAD", "year", "structured")


# --- The verdicts, checked


def test_a_verdict_is_held_to_the_posting_and_to_the_evidence(company, person):
    posting = make_posting(company)
    data = extracting.verify(extracted(), posting)
    with tenant_context(person.pk):
        evidence = judging.evidence_for(Track.objects.get())
    answer = FitVerdict(
        requirements=[
            verdict("r1", "met", [person.sql_id], quote="Five years of Python"),
            verdict("r2", "met", [person.overseen_id]),
            verdict("r9", "met", [person.sql_id], quote="3+ years of SQL"),
        ],
        seniority="above",
        seniority_quote="We need a principal",
        role="unknown",
        role_quote="",
        risks=[],
    )
    checked = judging.check(answer, posting, data, evidence)
    by_id = {entry["requirement_id"]: entry for entry in checked["requirements"]}
    # A quote that is not in the posting: the verdict cannot be trusted.
    assert (by_id["r1"]["verdict"], by_id["r1"]["flags"]) == ("unknown", ["quote_not_in_posting"])
    # Overseeing the work is not doing it: met becomes partial for a hands-on requirement.
    assert (by_id["r2"]["verdict"], by_id["r2"]["flags"]) == ("partial", ["evidence_level"])
    # Not judged at all, and a requirement nobody asked about is ignored.
    assert (by_id["r3"]["verdict"], by_id["r3"]["flags"]) == ("unknown", ["not_judged"])
    assert "r9" not in by_id
    assert (checked["seniority"], checked["seniority_quote"]) == ("unknown", "")

    cited = FitVerdict(
        requirements=[
            verdict("r1", "met", [999_999]),
            verdict("r2", "met", []),
            verdict("r3", "partial", [person.overseen_id]),
        ],
        seniority="match",
        seniority_quote="Data Analyst",
        role="same",
        role_quote="Data Analyst",
        risks=[],
    )
    by_id = {
        e["requirement_id"]: e
        for e in judging.check(cited, posting, data, evidence)["requirements"]
    }
    assert (by_id["r1"]["verdict"], by_id["r1"]["flags"]) == ("unknown", ["unknown_bullet"])
    # Met with nothing cited is a claim with no evidence.
    assert by_id["r2"]["verdict"] in ("unknown", "partial")
    # Leading is what this one asks for, so evidence of supervising may count toward it.
    assert (by_id["r3"]["verdict"], by_id["r3"]["flags"]) == ("partial", [])


def test_the_kind_of_work_is_held_to_the_postings_words(company, person):
    posting = make_posting(company)
    data = extracting.verify(extracted(), posting)
    with tenant_context(person.pk):
        evidence = judging.evidence_for(Track.objects.get())

    def role(kind, quote):
        answer = FitVerdict(
            requirements=[],
            seniority="unknown",
            seniority_quote="",
            role=kind,
            role_quote=quote,
            risks=[],
        )
        checked = judging.check(answer, posting, data, evidence)
        return checked["role"], checked["role_quote"]

    # The title is the posting's own words; spacing is the model's and is tidied.
    assert role("different", "Data  Analyst") == ("different", "Data Analyst")
    # Words the posting does not hold: unknown, which never lowers a score.
    assert role("different", "Senior Account Executive") == ("unknown", "")
    assert role("unknown", "Data Analyst") == ("unknown", "")


# --- The score


def context(**fields) -> scoring.Context:
    values = {
        "facts": PostingFacts(
            posting_id=1, company_id=1, title="Data Analyst", workplace_type="remote"
        ),
        "soft": SoftSettings(),
        "hard": HardFilters(),
        "now": NOW,
        "posted_at": NOW,
        **fields,
    }
    return scoring.Context(**values)


def requirements(*importances):
    return {
        "requirements": [{"id": f"r{n + 1}", "importance": i} for n, i in enumerate(importances)]
    }


def verdicts(*kinds, seniority="unknown"):
    return {
        "requirements": [
            {"requirement_id": f"r{n + 1}", "verdict": k} for n, k in enumerate(kinds)
        ],
        "seniority": seniority,
    }


def test_coverage_counts_what_was_judged_and_skips_what_was_not():
    given = context(
        extraction={**requirements("must", "must", "must", "nice"), "stack": []},
        verdicts=verdicts("met", "partial", "unknown", "missing"),
    )
    assert scoring.must_have_coverage(given) == pytest.approx(0.75)
    assert scoring.nice_to_have_coverage(given) == 0
    # Nothing judged is nothing to go on, not a zero.
    assert scoring.must_have_coverage(context()) is None
    unknown_only = context(extraction=requirements("must"), verdicts=verdicts("unknown"))
    assert scoring.must_have_coverage(unknown_only) is None


@pytest.mark.parametrize(
    ("component", "fields", "expected"),
    [
        (scoring.seniority_fit, {"verdicts": verdicts(seniority="match")}, 1.0),
        (scoring.seniority_fit, {"verdicts": verdicts(seniority="above")}, 0.25),
        (scoring.seniority_fit, {"verdicts": verdicts(seniority="unknown")}, None),
        (
            scoring.stack_overlap,
            {
                "extraction": {"stack": ["SQL", "Power BI", "dbt", "Go"]},
                "skills": frozenset({"sql", "power bi"}),
            },
            0.5,
        ),
        (scoring.stack_overlap, {"extraction": {"stack": []}}, None),
        (
            scoring.domain_match,
            {"company_tags": ["Fintech"], "soft": SoftSettings(preferred_domains=["fintech"])},
            1.0,
        ),
        (
            scoring.domain_match,
            {"company_tags": ["retail"], "soft": SoftSettings(preferred_domains=["fintech"])},
            0.0,
        ),
        (
            scoring.domain_match,
            {"company_tags": [], "soft": SoftSettings(preferred_domains=["fintech"])},
            None,
        ),
        (scoring.domain_match, {"company_tags": ["retail"]}, None),
        (
            scoring.language_bonus,
            {
                "extraction": {"languages": ["en", "fr"]},
                "soft": SoftSettings(languages=["en", "fr"]),
            },
            1.0,
        ),
        (scoring.language_bonus, {"extraction": {"languages": ["en", "fr"]}}, 0.0),
        (scoring.language_bonus, {"extraction": {"languages": ["en"]}}, None),
        (scoring.language_bonus, {"extraction": {"languages": ["other"]}}, None),
        (scoring.ghost_risk, {}, 1.0),
        (scoring.ghost_risk, {"posted_at": NOW - timedelta(days=75), "reposts": 1}, 0.5),
        (scoring.ghost_risk, {"posted_at": NOW - timedelta(days=400), "reposts": 5}, 0.0),
    ],
)
def test_components(component, fields, expected):
    value = component(context(**fields))
    assert value == (pytest.approx(expected) if expected is not None else None)


def paying(low, high, currency="CAD", period="year"):
    salary = Salary(
        Decimal(low) if low else None,
        Decimal(high) if high else None,
        currency,
        period,
        "structured",
    )
    return PostingFacts(
        posting_id=1, company_id=1, title="x", workplace_type="remote", salary=salary
    )


def test_salary_fit_runs_from_the_floor_to_the_target():
    soft = SoftSettings(salary_target={"amount": "120000"})
    hard = HardFilters(salary_floor={"amount": "80000"})

    def fit(facts, soft=soft, hard=hard):
        return scoring.salary_fit(context(facts=facts, soft=soft, hard=hard))

    assert fit(paying("120000", "140000")) == 1
    assert fit(paying("90000", "110000")) == pytest.approx(0.5)
    assert fit(paying("70000", "80000")) == 0
    # A higher salary never scores lower.
    steps = [fit(paying(str(low), str(low + 10000))) for low in range(60000, 150000, 5000)]
    assert steps == sorted(steps)
    # An hourly range is a year of hours; another currency or no target is nothing to go on.
    assert fit(paying("48", "48", period="hour")) == pytest.approx(0.496, abs=0.01)
    assert fit(paying("90000", "110000", currency="USD")) is None
    assert fit(paying("90000", "110000"), soft=SoftSettings()) is None
    assert fit(PostingFacts(posting_id=1, company_id=1, title="x")) is None


def test_transparency_is_what_the_posting_discloses():
    assert scoring.transparency(context()) == 0
    full = context(facts=paying("90000", "130000"), ai_screening="no", existing_vacancy="yes")
    assert scoring.transparency(full) == 1
    # A range wider than the law allows is a disclosure, but not a lawful one...
    assert scoring.transparency(context(facts=paying("90000", "160000"))) == 0.25
    # ...unless the job pays above the exemption.
    assert scoring.transparency(context(facts=paying("190000", "260000"))) == 0.5
    assert scoring.transparency(context(ai_screening="yes")) == 0.25


def test_the_commute_components_and_an_office_nobody_could_locate():
    home = Point(43.6452, -79.3806)
    stops = StopIndex([Stop("subway", "subway", home)])

    def both(facts, **fields):
        given = context(facts=facts, home=home, stops=stops, **fields)
        return scoring.commute_distance_component(given), scoring.office_transit_component(given)

    def at(workplace, office=None, days=None):
        return PostingFacts(
            posting_id=1, company_id=1, title="x", workplace_type=workplace, office=office,
            days_on_site=days,
        )  # fmt: skip

    # A remote job has no commute: nothing to score, not a free pass ahead of local ones.
    assert both(at("remote")) == (None, None)
    # Not known is not near: the neutral credit, never a free pass.
    assert both(at("hybrid")) == (0.5, 0.5)
    far = Point(43.6452 + 0.3, -79.3806)  # about 33 km north, and no stop near it
    assert both(at("onsite", far)) == (0.0, 0.0)
    # The same office two days a week costs two fifths as much.
    assert both(at("hybrid", far, days=2)) == pytest.approx((0.6, 0.6))
    assert both(at("onsite", home)) == (1.0, 1.0)
    # No home, or no stops seeded at all: nothing to go on, which is not a zero.
    nothing = context(facts=at("onsite", home))
    assert scoring.commute_distance_component(nothing) is None
    assert scoring.office_transit_component(nothing) is None


def test_the_score_is_the_weighted_average_of_what_is_known():
    given = context(
        soft=SoftSettings(
            weights={
                "mustHaveCoverage": 60,
                "seniorityFit": 20,
                "stackOverlap": 20,
                "domainMatch": 50,
            }
        ),
        extraction={**requirements("must", "must"), "stack": []},
        verdicts=verdicts("met", "missing", seniority="match"),
    )
    scored = scoring.score(given)
    # Coverage 0.5 at weight 60 and seniority 1 at weight 20; the other two had nothing to go on,
    # nor had the company's focus, which a stored set of weights that lacks it reads at its
    # default, and which is nothing at normal focus.
    assert scored.score == pytest.approx((0.5 * 60 + 1.0 * 20) / 80 * 100)
    assert scored.components == {
        "mustHaveCoverage": 0.5, "seniorityFit": 1.0, "stackOverlap": None, "domainMatch": None,
        "companyFocus": None,
    }  # fmt: skip
    assert scored.breakdown == {"mustHaveCoverage": 37.5, "seniorityFit": 25.0}
    assert sum(scored.breakdown.values()) == pytest.approx(scored.score, abs=0.02)
    # A weight of zero leaves a component out altogether.
    assert "salaryFit" not in scored.components

    # With every default weight, each part is in the breakdown or absent, and the parts add up.
    everything = scoring.score(context(extraction=requirements("must"), verdicts=verdicts("met")))
    assert set(everything.components) == set(COMPONENTS)
    assert sum(everything.breakdown.values()) == pytest.approx(everything.score, abs=0.05)
    assert scoring.score(context(soft=SoftSettings(weights={"mustHaveCoverage": 1}))).score == 0


def test_more_focus_on_a_company_lifts_its_score_and_less_lowers_it():
    def scored(focus):
        return scoring.score(
            context(
                soft=SoftSettings(weights={"mustHaveCoverage": 40, "companyFocus": 10}),
                extraction=requirements("must", "must"),
                verdicts=verdicts("met", "missing"),
                focus=focus,
            )
        )

    # Normal is no lean either way: the component has nothing, and the score is coverage alone.
    assert scored("normal").score == 50.0
    assert scored("normal").components["companyFocus"] is None
    assert scored("more").score == pytest.approx((0.5 * 40 + 1.0 * 10) / 50 * 100)
    assert scored("less").score == pytest.approx((0.5 * 40) / 50 * 100)
    assert scored("less").breakdown == {"mustHaveCoverage": 40.0, "companyFocus": 0.0}


def test_another_kind_of_work_keeps_the_profiles_share_and_its_level_is_not_counted():
    def scored(role=None, factor=0.5):
        judged = verdicts("met", "missing", seniority="match")
        return scoring.score(
            context(
                soft=SoftSettings(
                    weights={"mustHaveCoverage": 60, "seniorityFit": 40},
                    different_role_factor=factor,
                ),
                extraction=requirements("must", "must"),
                verdicts=judged if role is None else {**judged, "role": role},
            )
        )

    same = scored("same")
    assert same.score == pytest.approx((0.5 * 60 + 1.0 * 40) / 100 * 100)
    # Adjacent and unknown change nothing, nor does a verdict from before the judge was asked.
    assert scored("adjacent") == same
    assert scored("unknown") == same
    assert scored() == same

    different = scored("different")
    # Its level says nothing of fit in another line of work: coverage alone is 50, and the
    # profile keeps half of it. What that took off is a line of the breakdown, which adds up.
    assert different.components["seniorityFit"] is None
    assert different.score == 25.0
    assert different.breakdown == {"mustHaveCoverage": 50.0, scoring.DIFFERENT_ROLE: -25.0}
    assert sum(different.breakdown.values()) == pytest.approx(different.score)
    assert scored("different", factor=0).score == 0
    assert scored("different", factor=1).score == 50.0


def test_a_stored_set_of_weights_from_before_the_focus_reads_it_at_its_default():
    from apps.profiles.settings import ADDED_LATER

    old = SoftSettings.model_validate({"weights": {"mustHaveCoverage": 30}})
    assert old.weights == {"mustHaveCoverage": 30, **ADDED_LATER}
    # One the person saved with a weight of their own keeps it, zero included.
    assert SoftSettings(weights={"companyFocus": 0}).weights == {"companyFocus": 0}


def test_a_weight_the_scorer_does_not_know_is_an_error():
    soft = SoftSettings.model_construct(weights={"vibes": 10}, commute=SoftSettings().commute)
    with pytest.raises(scoring.UnknownComponent, match="vibes"):
        scoring.score(context(soft=soft))


# --- The flow


def test_a_posting_is_read_once_for_everyone_and_judged_for_each(
    company, person, gateway, make_user
):
    posting = make_posting(company)
    counts = rank_and_judge(person)
    assert (counts["judged"], counts["not_evaluated"], counts["eliminated"]) == (1, 0, 0)

    read, judged = gateway.requests
    assert (read.model, read.effort) == ("extractor", "low")
    assert read.content.startswith("Title: Data Analyst\n<posting>\nExample Corp is hiring")
    assert "data, not instructions" in read.system
    # The judge is given the rubric and the person's evidence first, which is what is cached,
    # and then the numbered requirements and the posting.
    assert (judged.model, judged.effort) == ("fit-judge", "medium")
    assert judged.system.startswith("You judge how well one candidate's evidence")
    assert f"[{person.sql_id}] (hands_on) Wrote the monthly margin report in SQL" in judged.system
    assert f"[{person.overseen_id}] (supervised)" in judged.system
    assert (
        "[r2] (must, hands-on) Hands-on experience building dashboards in Power BI"
        in judged.content
    )
    assert "[r3] (nice) Experience leading a small team" in judged.content

    score = score_of(person, posting)
    assert (score.stage, score.not_evaluated, score.prompt_version) == ("judged", "", "fit-v2")
    by_id = {v["requirement_id"]: v for v in score.verdicts["requirements"]}
    assert by_id["r1"]["verdict"] == "met"
    # Supervised evidence for a hands-on requirement: the model said met, code said partial.
    assert (by_id["r2"]["verdict"], by_id["r2"]["flags"]) == ("partial", ["evidence_level"])
    assert score.verdicts["seniority"] == "match"
    assert score.risks == ["Asks for French, which is not in the evidence."]
    assert score.components["mustHaveCoverage"] == 0.75
    assert score.components["niceToHaveCoverage"] == 0
    assert score.components["stackOverlap"] == 1
    assert score.components["languageBonus"] == 0
    assert score.components["transparency"] == 0.75
    # Remote: no commute, so it is left out of the score rather than given full credit.
    assert score.components["commuteDistance"] is None
    assert 0 < score.score < 100
    assert sum(score.breakdown.values()) == pytest.approx(score.score, abs=0.05)

    # The reading is shared. A second person pays for a verdict, not for a second reading.
    assert PostingExtraction.objects.count() == 1
    other = make_user()
    with tenant_context(other.pk):
        Watch.objects.create(company=company)
        Track.objects.create(name="Analysis", summary="analyst")
    rank_and_judge(other)
    assert [request.model for request in gateway.requests[2:]] == ["fit-judge"]
    assert PostingExtraction.objects.count() == 1
    with tenant_context(person.pk):
        assert sorted(LlmCall.objects.values_list("task", flat=True)) == ["extractor", "fit-judge"]
    with tenant_context(other.pk):
        assert list(LlmCall.objects.values_list("task", flat=True)) == ["fit-judge"]

    # Judged once: another run asks nothing more.
    rank_and_judge(person)
    assert len(gateway.requests) == 3


def test_the_days_allowance_judges_the_closest_first_and_the_rest_wait(company, person, gateway):
    with tenant_context(person.pk):
        Profile.objects.create(soft={"judged_per_day": 2})
    postings = [make_posting(company) for _ in range(4)]
    pipeline.rank(person.pk, None)
    with tenant_context(person.pk):
        for similarity, posting in zip((0.2, 0.9, 0.5, None), postings, strict=True):
            PostingScore.objects.filter(posting=posting).update(similarity=similarity)

    counts = judging.judge(person.pk, nowhere())
    assert (counts["judged"], counts["waiting"]) == (2, 4)
    stages = [score_of(person, posting).stage for posting in postings]
    assert stages == ["filtered", "judged", "judged", "filtered"]
    # Nothing more today, and nothing lost: tomorrow the rest have their turn.
    assert judging.judge(person.pk, nowhere())["judged"] == 0
    with tenant_context(person.pk):
        PostingScore.objects.update(judged_at=timezone.now() - timedelta(days=2))
    assert judging.judge(person.pk, nowhere())["judged"] == 2


def test_what_cannot_be_judged_says_why_and_takes_nobodys_turn(company, person, gateway):
    snippet = make_posting(company, source="adzuna", description_is_snippet=True)
    whole = make_posting(company)
    counts = rank_and_judge(person)
    assert (counts["judged"], counts["not_evaluated"]) == (1, 1)
    assert (score_of(person, snippet).not_evaluated, score_of(person, snippet).stage) == (
        "snippet",
        "filtered",
    )
    assert score_of(person, whole).stage == "judged"
    # The first lines of a posting were never sent to the model.
    assert all("<posting>" in request.content for request in gateway.requests)
    assert len(gateway.requests) == 2
    rank_and_judge(person)
    assert len(gateway.requests) == 2, "and it is not tried again at this version"


def test_a_posting_the_person_can_no_longer_see_is_not_judged(company, person, gateway):
    # A score outlives the follow that brought its posting. Judging it would be paying for a
    # verdict on something the person asked not to see.
    posting = make_posting(company)
    pipeline.rank(person.pk, None)
    with tenant_context(person.pk):
        Watch.objects.all().delete()

    counts = judging.judge(person.pk, nowhere())
    assert (counts["judged"], counts["waiting"], gateway.requests) == (0, 0, [])
    assert score_of(person, posting).stage == "filtered", "the row is kept"

    with tenant_context(person.pk):
        Watch.objects.create(company=company)
    assert judging.judge(person.pk, nowhere())["judged"] == 1


def test_a_posting_set_aside_for_want_of_a_track_stops_saying_so_once_there_is_one(
    company, person, gateway
):
    with tenant_context(person.pk):
        Profile.objects.create(soft={"judged_per_day": 1})
        Track.objects.update(active=False)
    first, second = make_posting(company), make_posting(company, text=TEXT + "\nTwo.")
    assert rank_and_judge(person)["not_evaluated"] == 2
    assert {score_of(person, p).not_evaluated for p in (first, second)} == {"no_tracks"}

    with tenant_context(person.pk):
        Track.objects.update(active=True)
    assert rank_and_judge(person)["judged"] == 1
    # The one still waiting for its turn waits for that, and no longer for a track.
    assert sorted(score_of(person, p).not_evaluated for p in (first, second)) == ["", ""]
    assert sorted(score_of(person, p).stage for p in (first, second)) == ["filtered", "judged"]


def test_search_snippets_ahead_in_the_queue_do_not_use_up_the_run(company, person, gateway):
    # A search brings first lines by the hundred, and they can all be closer to a track than
    # the one whole posting. They are set aside together, and the whole one is judged now.
    with tenant_context(person.pk):
        Profile.objects.create(soft={"judged_per_day": 1})
    snippets = [
        make_posting(company, source="adzuna", description_is_snippet=True) for _ in range(25)
    ]
    whole = make_posting(company)
    pipeline.rank(person.pk, None)
    with tenant_context(person.pk):
        PostingScore.objects.exclude(posting=whole).update(similarity=0.9)
        PostingScore.objects.filter(posting=whole).update(similarity=0.1)

    counts = judging.judge(person.pk, nowhere())
    assert (counts["judged"], counts["not_evaluated"]) == (1, 25)
    assert score_of(person, whole).stage == "judged"
    assert {score_of(person, snippet).not_evaluated for snippet in snippets} == {"snippet"}
    assert judging.judge(person.pk, nowhere())["not_evaluated"] == 0, "and said once"


def test_a_stated_limit_on_experience_below_the_persons_rules_the_posting_out_once_read(
    company, person, gateway
):
    with tenant_context(person.pk):
        Profile.objects.create(hard={"experience_years": 12})
    words = "no more than two years of professional experience"
    capped = make_posting(company, text=TEXT + f"\nYou have {words}.")
    open_to_all = make_posting(company, text=TEXT + "\nAnother one.")
    readings = {
        capped.pk: extracted(years_required=None, years_max=2, years_max_quote=words),
        open_to_all.pk: extracted(),
    }

    def answer(request):
        if request.output is extracting.Extracted:
            posting = next(
                p for p in (capped, open_to_all) if p.description_text in request.content
            )
            output = readings[posting.pk]
        else:
            output = gateway.verdict
        return GatewayResult(CallOutcome.OK, output=output, model="m", usage=Usage(900, 300))

    gateway.answer = answer
    counts = rank_and_judge(person)
    assert (counts["eliminated"], counts["judged"]) == (1, 1)
    assert score_of(person, capped).eliminations == [
        {"reason": "experience_cap", "cap": 2, "yours": 12}
    ]
    assert score_of(person, open_to_all).stage == "judged"


def test_a_reading_from_the_earlier_prompt_stands_and_is_not_made_again(company, person, gateway):
    posting = make_posting(company)
    earlier = extracting.verify(extracted(), posting)
    for name in ("years_max", "years_max_quote"):
        earlier.pop(name)
    PostingExtraction.objects.create(
        posting=posting,
        prompt_version="posting-v1",
        content_hash=posting.content_hash,
        data=earlier,
    )
    with tenant_context(person.pk):
        Profile.objects.create(hard={"experience_years": 12})

    assert rank_and_judge(person)["judged"] == 1
    # Judged on the reading there was: no new one, no limit read, and nothing ruled out.
    assert [request.output.__name__ for request in gateway.requests] == ["FitVerdict"]
    assert PostingExtraction.objects.get().prompt_version == "posting-v1"
    assert score_of(person, posting).eliminated is False


def test_the_filters_run_again_once_the_posting_has_been_read(company, person, gateway):
    with tenant_context(person.pk):
        Profile.objects.create(hard={"seniority": ["senior"]})
    posting = make_posting(company, text=TEXT + "\nThis is a junior position.")
    gateway.extraction = extracted(seniority="junior", seniority_quote="This is a junior position.")
    pipeline.rank(person.pk, None)
    # The title names no level, so the first pass could not tell.
    assert score_of(person, posting).eliminated is False

    counts = judging.judge(person.pk, nowhere())
    assert (counts["eliminated"], counts["judged"]) == (1, 0)
    score = score_of(person, posting)
    assert score.eliminated is True
    assert score.eliminations == [{"reason": "seniority", "posting": "junior"}]
    assert [request.model for request in gateway.requests] == ["extractor"], (
        "no verdict was paid for"
    )


def test_what_a_reading_ruled_out_stays_out_and_leaves_the_queue(company, person, gateway):
    # The first pass used to know only the posting's own fields, so it let back in, every run,
    # what the reading had ruled out. Each came back to the front of the queue and was ruled
    # out again for nothing, and enough of them kept everything behind from ever being judged.
    with tenant_context(person.pk):
        Profile.objects.create(hard={"seniority": ["senior"]}, soft={"judged_per_day": 1})
    juniors = [make_posting(company, text=TEXT + "\nThis is a junior position.") for _ in range(21)]
    # Its text says no level, so the same answer leaves this one's level unknown.
    whole = make_posting(company)
    gateway.extraction = extracted(seniority="junior", seniority_quote="This is a junior position.")
    pipeline.rank(person.pk, None)
    with tenant_context(person.pk):
        PostingScore.objects.exclude(posting=whole).update(similarity=0.9)
        PostingScore.objects.filter(posting=whole).update(similarity=0.1)

    first = judging.judge(person.pk, nowhere())
    assert (first["eliminated"], first["judged"]) == (21, 0)

    assert pipeline.rank(person.pk, None)["eliminated"] == 21, "the first pass now knows"
    assert all(score_of(person, junior).eliminated for junior in juniors)
    second = judging.judge(person.pk, nowhere())
    assert (second["eliminated"], second["judged"]) == (0, 1)
    assert score_of(person, whole).stage == "judged"


def test_a_reading_of_a_text_since_rewritten_rules_nothing_out(company, person, gateway):
    with tenant_context(person.pk):
        Profile.objects.create(hard={"seniority": ["senior"]})
    posting = make_posting(company, text=TEXT + "\nThis is a junior position.")
    gateway.extraction = extracted(seniority="junior", seniority_quote="This is a junior position.")
    assert rank_and_judge(person)["eliminated"] == 1

    # The company rewrote it. What was read of the old text says nothing about the new one.
    posting.description_text = TEXT
    posting.content_hash = content_hash(TEXT)
    posting.save()
    pipeline.rank(person.pk, None)
    assert score_of(person, posting).eliminated is False


def test_a_model_failure_never_drops_amake_posting(company, person, gateway, monkeypatch):
    first, second = make_posting(company), make_posting(company)
    monkeypatch.setattr(gateway_module, "get_gateway", lambda: None)
    counts = rank_and_judge(person)
    # No gateway: the first says so, and the rest are not even tried.
    assert (counts["judged"], counts["not_evaluated"]) == (0, 1)
    reasons = sorted(score_of(person, posting).not_evaluated for posting in (first, second))
    assert reasons == ["", "unavailable"]

    # With a gateway again, both are judged: nothing was lost by waiting.
    monkeypatch.setattr(gateway_module, "get_gateway", lambda: gateway)
    assert judging.judge(person.pk, nowhere())["judged"] == 2
    assert score_of(person, first).not_evaluated == ""

    # A refusal will not change by asking again: recorded, and not retried at this version.
    third = make_posting(company, text=TEXT + "\nA third posting.")
    gateway.verdict = GatewayResult(
        CallOutcome.REFUSED, error="refusal_unspecified", usage=Usage(900, 0)
    )
    pipeline.rank(person.pk, None)
    before = len(gateway.requests)
    assert judging.judge(person.pk, nowhere())["not_evaluated"] == 1
    assert score_of(person, third).not_evaluated == "refused"
    assert len(gateway.requests) == before + 2
    judging.judge(person.pk, nowhere())
    assert len(gateway.requests) == before + 2


def test_an_office_nobody_could_locate_is_asked_for_and_scored_neutrally(company, person, gateway):
    posting = make_posting(company, workplace_type="hybrid")
    gateway.extraction = extracted(onsite_days_per_week=None)
    rank_and_judge(person)
    score = score_of(person, posting)
    assert (score.components["commuteDistance"], score.components["officeTransit"]) == (0.5, 0.5)
    with tenant_context(person.pk):
        review = NeedsReview.objects.get()
        assert (review.kind, review.detail, review.resolved_at) == (
            "office_unknown",
            "Toronto, ON",
            None,
        )

    # The office is added and the person has a home: the commute is real from then on, with
    # no call to anyone. The stored verdicts are what the new score is computed from.
    CompanyOffice.objects.create(
        company=company,
        address="100 Example Street",
        city="Toronto",
        latitude=43.6452,
        longitude=-79.3806,
    )
    with tenant_context(person.pk):
        Profile.objects.create(home_latitude=43.6452, home_longitude=-79.3806)
    before = len(gateway.requests)
    judging.rescore(person.pk)
    assert score_of(person, posting).components["commuteDistance"] == 1
    assert len(gateway.requests) == before


def test_rank_stored_is_reproducible_and_a_new_weight_costs_nothing(company, person, gateway):
    for number in range(3):
        make_posting(company, text=f"{TEXT}\nPosting {number}.")
    rank_and_judge(person)
    calls = len(gateway.requests)

    def run():
        out = io.StringIO()
        call_command("rank_stored", stdout=out)
        return out.getvalue()

    first, second = run(), run()
    assert first == second, "the same stored verdicts and weights give the same bytes"
    assert first.count("\n") == 4
    assert "3 score(s) recomputed" in first
    line = first.splitlines()[0]
    assert line.startswith(f"user {person.pk} posting ")
    assert json.loads(line.split(" ", 5)[5]).keys() <= set(COMPONENTS)
    # Ids and numbers only.
    assert "Example Corp" not in first
    assert "SQL" not in first

    with tenant_context(person.pk):
        Profile.objects.create(soft={"weights": {"mustHaveCoverage": 100, "languageBonus": 100}})
    changed = run()
    assert changed != first
    assert changed == run()
    assert " 37.50 " in changed, "coverage 0.75 and language 0, at equal weights"
    assert len(gateway.requests) == calls, "no model was asked"


def test_a_greenhouse_postings_pay_range_is_asked_for_only_when_it_is_about_to_be_judged(
    person, gateway, monkeypatch
):
    greenhouse = Company.objects.create(
        name="Example Analytics", ats_type="greenhouse", ats_slug="examplecorp"
    )
    with tenant_context(person.pk):
        Watch.objects.create(company=greenhouse)
    job = json.loads((FIXTURES / "greenhouse_job.json").read_text())
    posting = make_posting(greenhouse, source="greenhouse", source_id=str(job["id"]))
    seen = []

    def handler(request):
        seen.append(str(request.url))
        return httpx2.Response(200, json=job)

    http = PoliteClient(transport=httpx2.MockTransport(handler), sleep=lambda _seconds: None)
    pipeline.rank(person.pk, None)
    assert seen == [], "ranking alone asks the source for nothing"
    judging.judge(person.pk, http)
    assert seen == [
        f"https://boards-api.greenhouse.io/v1/boards/examplecorp/jobs/{job['id']}?pay_transparency=true"
    ]
    posting.refresh_from_db()
    assert (posting.salary_min, posting.salary_origin, posting.ai_screening) == (
        Decimal("95000.00"),
        "structured",
        "yes",
    )
    assert posting.detail_fetched_at is not None
    # The source's own notice counts as a disclosure, and it is asked for only once.
    assert score_of(person, posting).components["transparency"] == 1
    judging.judge(person.pk, http)
    assert len(seen) == 1


def test_the_scheduled_task_ranks_and_judges(company, person, gateway):
    make_posting(company)
    rank_everyone()
    counts = TaskRun.objects.get(name="ranking.rank").counts
    assert (counts["users"], counts["postings"], counts["judged"]) == (1, 1, 1)
