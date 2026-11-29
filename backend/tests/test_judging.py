"""Ranking, stage three: the shared extraction, the verdicts and their checks, and the score."""

from __future__ import annotations

import io
import json
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import httpx2
import pytest
from django.core.management import call_command
from django.utils import timezone

from apps.companies.models import Company, CompanyOffice
from apps.experience import bank
from apps.geo.distance import Point
from apps.geo.index import Stop, StopIndex
from apps.llm import gateway as gateway_module
from apps.llm.gateway import GatewayResult, Usage
from apps.llm.models import CallOutcome, LlmCall
from apps.operations.models import TaskRun
from apps.postings.models import JobPosting
from apps.postings.services import content_hash
from apps.profiles.models import Profile, Track, Watch
from apps.profiles.settings import COMPONENTS, HardFilters, SoftSettings
from apps.ranking import extraction as extracting
from apps.ranking import judging, pipeline, scoring
from apps.ranking.extraction import Extracted, Requirement
from apps.ranking.facts import PostingFacts, Salary
from apps.ranking.judging import FitVerdict, RequirementVerdict
from apps.ranking.models import NeedsReview, PostingExtraction, PostingScore
from apps.ranking.tasks import rank_everyone
from apps.sources import breaker as breaker_module
from apps.sources.http import PoliteClient
from apps.tenancy.context import tenant_context
from tests.fakes import FakeGateway

pytestmark = pytest.mark.django_db

FIXTURES = Path(__file__).parent / "fixtures" / "sources"
NOW = timezone.now()

TEXT = """Example Corp is hiring a Data Analyst in Toronto.
Requirements:
- 3+ years of SQL
- Hands-on experience building dashboards in Power BI
- Experience leading a small team is a plus
We work in English and French.
The salary range is $80,000 - $95,000 CAD per year.
This posting is for an existing vacancy."""


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr(breaker_module, "wait_for", lambda _seconds: None)


def nowhere() -> PoliteClient:
    def refuse(_request):
        raise AssertionError("no request was expected")

    return PoliteClient(transport=httpx2.MockTransport(refuse), sleep=lambda _seconds: None)


def extracted(**changes) -> Extracted:
    fields = {
        "requirements": [
            Requirement(
                quote="3+ years of SQL", importance="must", category="skill", hands_on=True
            ),
            Requirement(
                quote="Hands-on experience building dashboards in Power BI",
                importance="must",
                category="experience",
                hands_on=True,
            ),
            Requirement(
                quote="Experience leading a small team",
                importance="nice",
                category="experience",
                hands_on=False,
            ),
        ],
        "stack": ["SQL", "Power BI"],
        "years_required": 3,
        "years_quote": "3+ years of SQL",
        "seniority": "unknown",
        "seniority_quote": "",
        "languages": ["en", "fr"],
        "languages_quote": "We work in English and French.",
        "onsite_days_per_week": None,
        "onsite_quote": "",
        "office_address": None,
        "salary_min": 80000,
        "salary_max": 95000,
        "salary_currency": "cad",
        "salary_period": "year",
        "salary_quote": "The salary range is $80,000 - $95,000 CAD per year.",
        "ai_screening": "unknown",
        "ai_screening_quote": "",
        "existing_vacancy": "yes",
        "existing_vacancy_quote": "This posting is for an existing vacancy.",
        **changes,
    }
    return Extracted(**fields)


def verdict(requirement_id, kind, bullets=(), quote=None) -> RequirementVerdict:
    quotes = {
        "r1": "3+ years of SQL",
        "r2": "Hands-on experience building dashboards in Power BI",
        "r3": "Experience leading a small team",
    }
    return RequirementVerdict(
        requirement_id=requirement_id,
        verdict=kind,
        bullet_ids=list(bullets),
        quote=quotes[requirement_id] if quote is None else quote,
    )


def _posting(company, text=TEXT, **fields):
    values = {
        "source": "lever",
        "source_id": str(JobPosting.objects.count() + 1),
        "company": company,
        "title": "Data Analyst",
        "description_text": text,
        "content_hash": content_hash(text),
        "location_text": "Toronto, ON",
        "workplace_type": "remote",
        "first_seen_at": NOW,
        "last_seen_at": NOW,
        **fields,
    }
    return JobPosting.objects.create(**values)


@pytest.fixture
def company():
    return Company.objects.create(
        name="Example Corp", ats_type="lever", ats_slug="examplecorp", tags=["fintech"]
    )


@pytest.fixture
def person(make_user, company):
    """A member who follows the company, with one track and a small bank."""
    user = make_user()
    with tenant_context(user.pk):
        Watch.objects.create(company=company)
        track = Track.objects.create(name="Data analysis", summary="analyst")
        role = bank.create_role(bank.RoleFields(title="Analyst", organisation="Example Retail Ltd"))
        sql = bank.add_bullet(
            role,
            bank.BulletFields(
                text="Wrote the monthly margin report in SQL", evidence_level="hands_on",
                skills=["SQL", "Excel"],
            ),
        )  # fmt: skip
        overseen = bank.add_bullet(
            role,
            bank.BulletFields(
                text="Supervised the contractor who built the Power BI dashboards",
                evidence_level="supervised", skills=["Power BI"],
            ),
        )  # fmt: skip
    user.track_id, user.sql_id, user.overseen_id = track.pk, sql.pk, overseen.pk
    return user


@pytest.fixture
def gateway(monkeypatch, person):
    """Answers the extractor and the judge, each with a faithful answer by default."""
    fake = FakeGateway()
    fake.extraction = extracted()
    fake.verdict = FitVerdict(
        requirements=[
            verdict("r1", "met", [person.sql_id]),
            verdict("r2", "met", [person.overseen_id]),
            verdict("r3", "missing"),
        ],
        seniority="match",
        seniority_quote="Example Corp is hiring a Data Analyst",
        risks=["Asks for French, which is not in the evidence."],
    )

    def answer(request):
        output = fake.extraction if request.output is Extracted else fake.verdict
        if isinstance(output, GatewayResult):
            return output
        return GatewayResult(
            CallOutcome.OK, output=output, model="claude-opus-5-5", usage=Usage(900, 300)
        )

    fake.answer = answer
    monkeypatch.setattr(gateway_module, "get_gateway", lambda: fake)
    return fake


def _rank_and_judge(user):
    pipeline.rank(user.pk, None)
    return judging.judge(user.pk, nowhere())


def _score(user, posting):
    with tenant_context(user.pk):
        return PostingScore.objects.get(posting=posting)


# --- The shared extraction, checked


def test_what_the_posting_does_not_say_is_dropped_from_its_reading(company):
    posting = _posting(company)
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


def test_a_disagreement_with_the_sources_own_fields_is_named(company):
    posting = _posting(
        company, salary_min=Decimal("90000"), salary_max=Decimal("110000"),
        salary_currency="CAD", salary_period="year", salary_origin="structured", ai_screening="yes",
    )  # fmt: skip
    said = extracted(
        ai_screening="no", ai_screening_quote="This posting is for an existing vacancy."
    )
    assert extracting.verify(said, posting)["conflicts"] == ["salary", "ai_screening"]
    # The structured value is the one the facts use.
    facts = judging.facts_with(posting, extracting.verify(said, posting), "CAD")
    assert facts.salary == Salary(Decimal("90000"), Decimal("110000"), "CAD", "year", "structured")


# --- The verdicts, checked


def test_a_verdict_is_held_to_the_posting_and_to_the_evidence(company, person):
    posting = _posting(company)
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

    assert both(at("remote")) == (1.0, 1.0)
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
    # Coverage 0.5 at weight 60 and seniority 1 at weight 20; the other two had nothing to go on.
    assert scored.score == pytest.approx((0.5 * 60 + 1.0 * 20) / 80 * 100)
    assert scored.components == {
        "mustHaveCoverage": 0.5, "seniorityFit": 1.0, "stackOverlap": None, "domainMatch": None,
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


def test_a_weight_the_scorer_does_not_know_is_an_error():
    soft = SoftSettings.model_construct(weights={"vibes": 10}, commute=SoftSettings().commute)
    with pytest.raises(scoring.UnknownComponent, match="vibes"):
        scoring.score(context(soft=soft))


# --- The flow


def test_a_posting_is_read_once_for_everyone_and_judged_for_each(
    company, person, gateway, make_user
):
    posting = _posting(company)
    counts = _rank_and_judge(person)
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

    score = _score(person, posting)
    assert (score.stage, score.not_evaluated, score.prompt_version) == ("judged", "", "fit-v1")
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
    assert score.components["commuteDistance"] == 1
    assert 0 < score.score < 100
    assert sum(score.breakdown.values()) == pytest.approx(score.score, abs=0.05)

    # The reading is shared. A second person pays for a verdict, not for a second reading.
    assert PostingExtraction.objects.count() == 1
    other = make_user()
    with tenant_context(other.pk):
        Watch.objects.create(company=company)
        Track.objects.create(name="Analysis", summary="analyst")
    _rank_and_judge(other)
    assert [request.model for request in gateway.requests[2:]] == ["fit-judge"]
    assert PostingExtraction.objects.count() == 1
    with tenant_context(person.pk):
        assert sorted(LlmCall.objects.values_list("task", flat=True)) == ["extractor", "fit-judge"]
    with tenant_context(other.pk):
        assert list(LlmCall.objects.values_list("task", flat=True)) == ["fit-judge"]

    # Judged once: another run asks nothing more.
    _rank_and_judge(person)
    assert len(gateway.requests) == 3


def test_the_days_allowance_judges_the_closest_first_and_the_rest_wait(company, person, gateway):
    with tenant_context(person.pk):
        Profile.objects.create(soft={"judged_per_day": 2})
    postings = [_posting(company) for _ in range(4)]
    pipeline.rank(person.pk, None)
    with tenant_context(person.pk):
        for similarity, posting in zip((0.2, 0.9, 0.5, None), postings, strict=True):
            PostingScore.objects.filter(posting=posting).update(similarity=similarity)

    counts = judging.judge(person.pk, nowhere())
    assert (counts["judged"], counts["waiting"]) == (2, 4)
    stages = [_score(person, posting).stage for posting in postings]
    assert stages == ["filtered", "judged", "judged", "filtered"]
    # Nothing more today, and nothing lost: tomorrow the rest have their turn.
    assert judging.judge(person.pk, nowhere())["judged"] == 0
    with tenant_context(person.pk):
        PostingScore.objects.update(judged_at=timezone.now() - timedelta(days=2))
    assert judging.judge(person.pk, nowhere())["judged"] == 2


def test_what_cannot_be_judged_says_why_and_takes_nobodys_turn(company, person, gateway):
    snippet = _posting(company, source="adzuna", description_is_snippet=True)
    whole = _posting(company)
    counts = _rank_and_judge(person)
    assert (counts["judged"], counts["not_evaluated"]) == (1, 1)
    assert (_score(person, snippet).not_evaluated, _score(person, snippet).stage) == (
        "snippet",
        "filtered",
    )
    assert _score(person, whole).stage == "judged"
    # The first lines of a posting were never sent to the model.
    assert all("<posting>" in request.content for request in gateway.requests)
    assert len(gateway.requests) == 2
    _rank_and_judge(person)
    assert len(gateway.requests) == 2, "and it is not tried again at this version"


def test_the_filters_run_again_once_the_posting_has_been_read(company, person, gateway):
    with tenant_context(person.pk):
        Profile.objects.create(hard={"seniority": ["senior"]})
    posting = _posting(company, text=TEXT + "\nThis is a junior position.")
    gateway.extraction = extracted(seniority="junior", seniority_quote="This is a junior position.")
    pipeline.rank(person.pk, None)
    # The title names no level, so the first pass could not tell.
    assert _score(person, posting).eliminated is False

    counts = judging.judge(person.pk, nowhere())
    assert (counts["eliminated"], counts["judged"]) == (1, 0)
    score = _score(person, posting)
    assert score.eliminated is True
    assert score.eliminations == [{"reason": "seniority", "posting": "junior"}]
    assert [request.model for request in gateway.requests] == ["extractor"], (
        "no verdict was paid for"
    )


def test_a_model_failure_never_drops_a_posting(company, person, gateway, monkeypatch):
    first, second = _posting(company), _posting(company)
    monkeypatch.setattr(gateway_module, "get_gateway", lambda: None)
    counts = _rank_and_judge(person)
    # No gateway: the first says so, and the rest are not even tried.
    assert (counts["judged"], counts["not_evaluated"]) == (0, 1)
    reasons = sorted(_score(person, posting).not_evaluated for posting in (first, second))
    assert reasons == ["", "unavailable"]

    # With a gateway again, both are judged: nothing was lost by waiting.
    monkeypatch.setattr(gateway_module, "get_gateway", lambda: gateway)
    assert judging.judge(person.pk, nowhere())["judged"] == 2
    assert _score(person, first).not_evaluated == ""

    # A refusal will not change by asking again: recorded, and not retried at this version.
    third = _posting(company, text=TEXT + "\nA third posting.")
    gateway.verdict = GatewayResult(
        CallOutcome.REFUSED, error="refusal_unspecified", usage=Usage(900, 0)
    )
    pipeline.rank(person.pk, None)
    before = len(gateway.requests)
    assert judging.judge(person.pk, nowhere())["not_evaluated"] == 1
    assert _score(person, third).not_evaluated == "refused"
    assert len(gateway.requests) == before + 2
    judging.judge(person.pk, nowhere())
    assert len(gateway.requests) == before + 2


def test_an_office_nobody_could_locate_is_asked_for_and_scored_neutrally(company, person, gateway):
    posting = _posting(company, workplace_type="hybrid")
    gateway.extraction = extracted(onsite_days_per_week=None)
    _rank_and_judge(person)
    score = _score(person, posting)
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
    assert _score(person, posting).components["commuteDistance"] == 1
    assert len(gateway.requests) == before


def test_rank_stored_is_reproducible_and_a_new_weight_costs_nothing(company, person, gateway):
    for number in range(3):
        _posting(company, text=f"{TEXT}\nPosting {number}.")
    _rank_and_judge(person)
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
    posting = _posting(greenhouse, source="greenhouse", source_id=str(job["id"]))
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
    assert _score(person, posting).components["transparency"] == 1
    judging.judge(person.pk, http)
    assert len(seen) == 1


def test_the_scheduled_task_ranks_and_judges(company, person, gateway):
    _posting(company)
    rank_everyone()
    counts = TaskRun.objects.get(name="ranking.rank").counts
    assert (counts["users"], counts["postings"], counts["judged"]) == (1, 1, 1)
