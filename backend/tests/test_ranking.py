"""Ranking, stages one and two: facts read by rules, hard filters with their reasons, and the
comparison of postings with a person's tracks."""

from __future__ import annotations

import logging
from decimal import Decimal

import pytest
from django.utils import timezone

from apps.accounts.models import Role
from apps.companies.models import Company, CompanyOffice
from apps.experience import bank
from apps.geo.distance import Point
from apps.llm.models import LlmCall
from apps.operations.models import TaskRun
from apps.postings.models import JobPosting
from apps.postings.services import content_hash
from apps.profiles.models import Profile, SavedSearch, SearchMatch, Track, Watch
from apps.profiles.settings import COMPONENTS, HardFilters, SoftSettings, TrackFilters
from apps.ranking import filters, pipeline, rules
from apps.ranking.facts import PostingFacts, Salary, facts_of
from apps.ranking.models import PostingEmbedding, PostingScore
from apps.ranking.tasks import rank_everyone
from apps.tenancy.context import tenant_context
from tests.fakes import FakeEmbedder

pytestmark = pytest.mark.django_db

JSON = "application/json"
UNION = Point(43.6452, -79.3806)


# --- Facts read by rules


@pytest.mark.parametrize(
    ("title", "level"),
    [
        ("Senior Data Analyst", "senior"),
        ("Sr. Developer", "senior"),
        ("Lead Designer", "senior"),
        ("Staff Engineer", "staff"),
        ("Principal Engineer", "principal"),
        ("Engineering Manager", "manager"),
        ("Senior Manager, Analytics", "manager"),
        ("Director, Analytics", "director"),
        ("Head of Data", "director"),
        ("Junior Analyst", "junior"),
        ("Software Developer Intern", "intern"),
        ("Analyste intermédiaire", "intermediate"),
        # A title that names no level says nothing about level.
        ("Data Analyst", None),
        ("Seniority Systems Analyst", None),
    ],
)
def test_a_level_is_read_from_a_title_only_when_the_title_names_one(title, level):
    assert rules.seniority_from_title(title) == level


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("The salary range is $95,000 - $115,000 CAD.", ("95000", "115000", "CAD", "year")),
        ("CA$90k to 110k per year", ("90000", "110000", "CAD", "year")),
        ("$90 - 110k base", ("90000", "110000", "", "year")),
        ("USD $120,000 \N{EN DASH} $150,000", ("120000", "150000", "USD", "year")),
        ("Pay: $40 - $55 per hour", ("40", "55", "", "hour")),
        # Not known facts: a lone figure, a range with no unit, a sum that is not pay.
        ("$40 - $55", None),
        ("Budget of $2,000,000", None),
        ("We raised $50 to 60 million", None),
        ("Salary: competitive", None),
        ("", None),
    ],
)
def test_a_pay_range_is_read_from_text_only_when_it_is_plainly_one(text, expected):
    read = rules.salary_from_text(text)
    if expected is None:
        assert read is None
    else:
        assert (str(read.low), str(read.high), read.currency, read.period) == expected


def test_the_language_of_a_text_is_told_only_when_it_is_plain():
    french = "Nous cherchons une personne avec de l'expérience pour notre équipe. " * 3
    english = "We are looking for a person with experience for our team and this role. " * 3
    assert (rules.language_of(french), rules.language_of(english)) == ("fr", "en")
    assert rules.language_of("Data Analyst") == ""
    assert rules.language_of(french + english) == ""


def _posting(company=None, **fields):
    now = timezone.now()
    defaults = {
        "source": "greenhouse",
        "source_id": str(JobPosting.objects.count() + 1),
        "company": company,
        "title": "Data Analyst",
        "description_text": "Example Corp needs an analyst who knows sql.",
        "first_seen_at": now,
        "last_seen_at": now,
    }
    values = {**defaults, **fields}
    values.setdefault("content_hash", content_hash(values["description_text"]))
    return JobPosting.objects.create(**values)


def test_structured_fields_come_first_and_text_fills_only_what_they_leave():
    stated = _posting(
        description_text="Pays $50,000 - $60,000.",
        salary_min=Decimal("95000"), salary_max=Decimal("115000"), salary_currency="CAD",
        salary_period="year", salary_origin="structured",
        workplace_type="hybrid", location_text="Toronto, ON", locations=["Toronto, ON", "Waterloo"],
        city="Toronto", title="Senior Data Analyst",
    )  # fmt: skip
    facts = facts_of(stated)
    assert facts.salary == Salary(Decimal("95000"), Decimal("115000"), "CAD", "year", "structured")
    assert facts.places == ["Toronto, ON", "Waterloo", "Toronto"]
    assert (facts.seniority, facts.workplace_type) == ("senior", "hybrid")

    silent = facts_of(_posting(description_text="Pays $50,000 - $60,000."), default_currency="CAD")
    assert silent.salary == Salary(Decimal("50000"), Decimal("60000"), "CAD", "year", "text")
    # An aggregator's first lines are not read for a salary: the range may be someone else's.
    snippet = _posting(description_text="Pays $50,000 - $60,000.", description_is_snippet=True)
    assert facts_of(snippet).salary is None
    assert facts_of(_posting()).salary is None


# --- The hard filters


def facts(**fields) -> PostingFacts:
    return PostingFacts(**{"posting_id": 1, "company_id": None, "title": "Data Analyst", **fields})


def hard(**fields) -> HardFilters:
    return HardFilters.model_validate(fields)


def reasons(result) -> list[str]:
    return [rejection["reason"] for rejection in result.rejections]


def test_with_no_filters_everything_passes():
    result = filters.apply(facts(), hard())
    assert (result.decision, result.rejections, result.reviews) == ("pass", [], [])


def test_each_filter_rules_out_on_a_known_fact_and_says_which():
    yearly = Salary(Decimal("60000"), Decimal("70000"), "CAD", "year", "structured")
    cases = [
        (
            facts(workplace_type="onsite"),
            hard(workplace_types=["remote", "hybrid"]),
            "workplace_type",
        ),
        (facts(places=["Vancouver, BC"]), hard(locations=["Toronto", "Mississauga"]), "location"),
        (facts(salary=yearly), hard(salary_floor={"amount": "80000"}), "salary_floor"),
        (facts(seniority="junior"), hard(seniority=["senior", "staff"]), "seniority"),
        (
            facts(employment_type="contract"),
            hard(employment_types=["full_time"]),
            "employment_type",
        ),
        (
            facts(workplace_type="hybrid", office=Point(43.90, -79.38)),
            hard(max_commute_km=20),
            "commute",
        ),
        (facts(years_max=3), hard(experience_years=12), "experience_cap"),
    ]
    for given, wanted, reason in cases:
        result = filters.apply(given, wanted, UNION)
        assert (result.decision, reasons(result)) == ("reject", [reason]), reason
    # The record carries the values that decided it, so the feed can show them.
    floor = filters.apply(facts(salary=yearly), hard(salary_floor={"amount": "80000"}))
    assert floor.rejections == [
        {"reason": "salary_floor", "posting_top": "70000", "floor": "80000", "origin": "structured"}
    ]


def test_a_limit_on_experience_rules_out_only_when_stated_and_below_the_persons_years():
    assert filters.apply(facts(years_max=3), hard(experience_years=12)).rejections == [
        {"reason": "experience_cap", "cap": 3, "yours": 12}
    ]
    # At the limit is within it; no years given or no limit stated is no question at all.
    for given, wanted in (
        (facts(years_max=3), hard(experience_years=3)),
        (facts(years_max=3), hard()),
        (facts(), hard(experience_years=12)),
    ):
        assert filters.apply(given, wanted).decision == "pass"


def test_a_fact_that_is_not_known_never_rules_a_posting_out():
    every = hard(
        workplace_types=["remote"],
        locations=["Toronto"],
        salary_floor={"amount": "80000"},
        seniority=["senior"],
        employment_types=["full_time"],
        max_commute_km=20,
    )
    result = filters.apply(facts(), every, UNION)
    assert result.rejections == []
    assert result.decision == "review"
    assert [review["field"] for review in result.reviews] == [
        "workplace_type",
        "location",
        "salary",
        "seniority",
        "employment_type",
        "commute",
    ]


def test_pay_is_compared_like_with_like_or_not_at_all():
    floor = hard(salary_floor={"amount": "80000", "currency": "CAD", "period": "year"})

    def decided(salary):
        return filters.apply(facts(salary=salary), floor)

    # Only the top of the range can rule a posting out.
    straddling = Salary(Decimal("70000"), Decimal("90000"), "CAD", "year", "text")
    assert decided(straddling).decision == "pass"
    # An hourly range is a year of hours; 30 an hour is under the floor, 45 is not.
    assert reasons(decided(Salary(Decimal("25"), Decimal("30"), "CAD", "hour", "text"))) == [
        "salary_floor"
    ]
    assert decided(Salary(Decimal("40"), Decimal("45"), "CAD", "hour", "text")).decision == "pass"
    # Another currency, no currency, or a period nobody stated: not a known fact.
    for unknown in (
        Salary(Decimal("50000"), Decimal("60000"), "USD", "year", "structured"),
        Salary(Decimal("50000"), Decimal("60000"), "", "year", "text"),
        Salary(Decimal("50000"), Decimal("60000"), "CAD", "unknown", "structured"),
    ):
        outcome = decided(unknown)
        assert (outcome.rejections, outcome.reviews[0]["field"]) == ([], "salary")
    # A floor stated by the month is a year of months.
    monthly = hard(salary_floor={"amount": "7000", "period": "month"})
    low = Salary(Decimal("60000"), Decimal("70000"), "CAD", "year", "structured")
    assert reasons(filters.apply(facts(salary=low), monthly)) == ["salary_floor"]


def test_a_remote_posting_is_not_held_to_a_place_or_a_commute():
    wanted = hard(locations=["Toronto"], max_commute_km=5)
    remote = facts(
        workplace_type="remote", places=["Remote - Canada"], office=Point(49.28, -123.12)
    )
    assert filters.apply(remote, wanted, UNION).decision == "pass"
    # A place is matched by whole words, whatever its accents or capitals.
    assert (
        filters.apply(facts(places=["MONTRÉAL, QC"]), hard(locations=["Montreal"])).decision
        == "pass"
    )
    assert reasons(
        filters.apply(facts(places=["Torontonian Suites"]), hard(locations=["Toronto"]))
    ) == ["location"]


def test_a_tracks_own_filters_replace_the_profiles_where_it_sets_any():
    profile = hard(workplace_types=["remote"], locations=["Toronto"], seniority=["senior"])
    track = TrackFilters(workplace_types=["hybrid", "onsite"])
    merged = filters.effective(profile, track)
    assert merged.workplace_types == ["hybrid", "onsite"]
    assert (merged.locations, merged.seniority) == (["Toronto"], ["senior"])
    assert filters.effective(profile, None) == profile


# --- Soft settings


def test_weights_under_an_unknown_name_are_an_error(make_user, client_for):
    client = client_for(make_user())
    defaults = client.get("/api/profile").json()["soft"]
    assert set(defaults["weights"]) == set(COMPONENTS)
    assert (defaults["judged_per_day"], defaults["languages"]) == (20, ["en"])
    assert defaults["commute"]["transit_ladder"][0]["modes"] == ["subway", "light_rail"]

    def save(soft):
        return client.patch("/api/profile", data={"soft": soft}, content_type=JSON)

    saved = save({"weights": {"mustHaveCoverage": 50, "salaryFit": 0}, "languages": ["EN", "fr"]})
    assert saved.status_code == 200
    # A component added after weights could be saved reads at its default when left out.
    assert saved.json()["soft"]["weights"] == {
        "mustHaveCoverage": 50.0,
        "salaryFit": 0.0,
        "companyFocus": 10.0,
    }
    assert saved.json()["soft"]["languages"] == ["en", "fr"]
    refused = save({"weights": {"mustHaveCoverage": 50, "vibes": 10}})
    assert refused.status_code == 422
    assert "unknown components: vibes" in str(refused.json())
    for bad in ({"weights": {"salaryFit": -1}}, {"judged_per_day": 500}, {"languages": ["french"]}):
        assert save(bad).status_code == 422


def test_a_profile_older_than_the_ranking_reads_as_the_defaults(make_user, client_for):
    user = make_user()
    with tenant_context(user.pk):
        Profile.objects.create(hard={"locations": ["Toronto"]}, notify={"follow_up_after_days": 10})
    profile = client_for(user).get("/api/profile").json()
    # The row was written before `soft` existed, and nothing about it had to change.
    assert profile["hard"]["locations"] == ["Toronto"]
    assert profile["notify"]["follow_up_after_days"] == 10
    assert profile["soft"] == SoftSettings().model_dump(mode="json")


# --- The pipeline


@pytest.fixture
def member(make_user):
    return make_user()


@pytest.fixture
def company():
    return Company.objects.create(
        name="Example Corp", ats_type="greenhouse", ats_slug="examplecorp"
    )


def _follow(user, company):
    with tenant_context(user.pk):
        Watch.objects.create(company=company)


def _track(user, name, summary, **fields):
    with tenant_context(user.pk):
        return Track.objects.create(name=name, summary=summary, **fields)


def _scores(user):
    with tenant_context(user.pk):
        return {score.posting_id: score for score in PostingScore.objects.all()}


def test_a_person_ranks_only_what_they_can_see(member, company, make_user):
    other_company = Company.objects.create(name="Example Labs")
    followed = _posting(company)
    found = _posting(None, source="adzuna", title="Analyst found by a search")
    unseen = _posting(other_company)
    closed = _posting(company, closed_at=timezone.now())
    repeat = _posting(company, source="adzuna", canonical_posting=followed)
    _follow(member, company)
    with tenant_context(member.pk):
        search = SavedSearch.objects.create(name="Analysts", what="analyst")
        SearchMatch.objects.create(
            saved_search=search, posting=found, query="analyst",
            first_matched_at=timezone.now(), last_matched_at=timezone.now(),
        )  # fmt: skip

    counts = pipeline.rank(member.pk, None)
    assert (counts["postings"], counts["passed"], counts["eliminated"]) == (2, 2, 0)
    assert set(_scores(member)) == {followed.pk, found.pk}
    for absent in (unseen, closed, repeat):
        assert absent.pk not in _scores(member)
    # Nobody else's ranking is touched, and theirs is not this person's.
    assert _scores(make_user()) == {}


def test_what_is_ruled_out_is_kept_with_its_reason(member, company):
    _follow(member, company)
    with tenant_context(member.pk):
        Profile.objects.create(hard={"workplace_types": ["remote"], "seniority": ["senior"]})
    onsite = _posting(company, workplace_type="onsite", title="Senior Analyst")
    unknown = _posting(company, title="Analyst")
    counts = pipeline.rank(member.pk, None)
    assert (counts["eliminated"], counts["passed"]) == (1, 1)
    scores = _scores(member)
    assert scores[onsite.pk].eliminated is True
    assert scores[onsite.pk].eliminations == [{"reason": "workplace_type", "posting": "onsite"}]
    # Not ruled out, and the facts it could not be checked on are on record.
    assert scores[unknown.pk].eliminated is False
    assert [review["field"] for review in scores[unknown.pk].reviews] == [
        "workplace_type",
        "seniority",
    ]

    # The filters change; the next run changes its mind and says so.
    with tenant_context(member.pk):
        Profile.objects.update(hard={})
    pipeline.rank(member.pk, None)
    assert _scores(member)[onsite.pk].eliminated is False
    assert _scores(member)[onsite.pk].eliminations == []


def test_a_posting_is_ruled_out_only_when_every_track_rules_it_out(member, company):
    _follow(member, company)
    with tenant_context(member.pk):
        Profile.objects.create(hard={"workplace_types": ["remote"]})
    _track(member, "Remote only", "analyst")
    flexible = _track(
        member, "On site too", "manager", filter_overrides={"workplace_types": ["onsite"]}
    )
    onsite = _posting(company, workplace_type="onsite")
    hybrid = _posting(company, workplace_type="hybrid")

    pipeline.rank(member.pk, FakeEmbedder())
    scores = _scores(member)
    assert scores[onsite.pk].eliminated is False
    # It is compared only with the track that did not rule it out, close or not.
    assert scores[onsite.pk].track_id == flexible.pk
    assert scores[hybrid.pk].eliminated is True
    assert scores[hybrid.pk].eliminations == [{"reason": "workplace_type", "posting": "hybrid"}]
    assert scores[hybrid.pk].similarity is None


def test_the_commute_cap_uses_the_office_in_the_postings_own_city(member, company):
    _follow(member, company)
    CompanyOffice.objects.create(
        company=company, address="1 Far Road", city="Barrie", latitude=44.39, longitude=-79.69
    )
    with tenant_context(member.pk):
        Profile.objects.create(
            hard={"max_commute_km": 25},
            home_latitude=UNION.latitude,
            home_longitude=UNION.longitude,
        )
    far = _posting(company, workplace_type="onsite", location_text="Barrie, ON")
    elsewhere = _posting(company, workplace_type="onsite", location_text="Ottawa, ON")
    remote = _posting(company, workplace_type="remote", location_text="Barrie, ON")
    pipeline.rank(member.pk, None)
    scores = _scores(member)
    assert scores[far.pk].eliminations[0]["reason"] == "commute"
    assert scores[far.pk].eliminations[0]["cap"] == 25
    # No office known in that city: not a known fact, so not a reason.
    assert scores[elsewhere.pk].eliminated is False
    assert scores[elsewhere.pk].reviews == [
        {"field": "commute", "reason": "home or office not known"}
    ]
    assert scores[remote.pk].eliminated is False


def test_postings_are_compared_with_the_tracks_and_the_closest_wins(member, company):
    _follow(member, company)
    analysis = _track(member, "Data analysis", "analyst who writes sql")
    _track(member, "Engineering", "python engineer")
    with tenant_context(member.pk):
        role = bank.create_role(bank.RoleFields(title="Analyst", organisation="Example Corp"))
        bank.add_bullet(
            role,
            bank.BulletFields(
                text="Built sql reports as an analyst", evidence_level="hands_on",
                track_ids=[analysis.pk],
            ),
        )  # fmt: skip
    for_analyst = _posting(company, title="Analyst", description_text="An analyst who knows sql.")
    for_engineer = _posting(company, title="Engineer", description_text="A python engineer.")
    for_nobody = _posting(company, title="Nurse", description_text="A registered nurse.")

    embedder = FakeEmbedder()
    counts = pipeline.rank(member.pk, embedder)
    assert (counts["embedded"], counts["compared"]) == (3, 3)
    scores = _scores(member)
    assert scores[for_analyst.pk].track_id == analysis.pk
    assert scores[for_analyst.pk].stage == "embedded"
    assert scores[for_analyst.pk].similarity > 0.9
    assert scores[for_engineer.pk].track_id != analysis.pk
    assert scores[for_nobody.pk].similarity < 0.2
    # The track was compared as its titles, its summary and the bank's bullets that count.
    assert "Built sql reports as an analyst" in embedder.batches[0][0]
    assert "Built sql reports" not in embedder.batches[0][1]
    assert "Analyst\n\nAn analyst who knows sql." in embedder.batches[1]

    # The vectors are shared and kept: a second run asks for nothing.
    assert PostingEmbedding.objects.count() == 3
    again = FakeEmbedder()
    assert pipeline.rank(member.pk, again)["embedded"] == 0
    assert again.batches == []
    # A rewritten posting and an edited track are embedded again, and only they are.
    JobPosting.objects.filter(pk=for_nobody.pk).update(
        description_text="An analyst after all.", content_hash=content_hash("An analyst after all.")
    )
    with tenant_context(member.pk):
        Track.objects.filter(pk=analysis.pk).update(summary="analyst, sql, python")
    pipeline.rank(member.pk, again)
    assert [len(batch) for batch in again.batches] == [1, 1]
    assert _scores(member)[for_nobody.pk].similarity > 0.5


def test_embedding_is_recorded_and_bounded_and_its_failure_loses_nothing(member, company, settings):
    _follow(member, company)
    _track(member, "Data analysis", "analyst")
    for number in range(5):
        _posting(company, title=f"Analyst {number}")

    failing = FakeEmbedder(fail_with="http_404")
    counts = pipeline.rank(member.pk, failing)
    assert (counts["passed"], counts["embedded"], counts["compared"]) == (5, 0, 0)
    # Still filtered and kept; the failed request is on record with its reason.
    assert all(score.stage == "filtered" for score in _scores(member).values())
    with tenant_context(member.pk):
        failed = LlmCall.objects.get()
        assert (failed.task, failed.outcome, failed.error) == ("embedder", "error", "http_404")

    settings.EMBEDDING_BATCH_SIZE = 2
    settings.EMBEDDINGS_DAILY_TEXTS_PER_USER = 4
    working = FakeEmbedder()
    counts = pipeline.rank(member.pk, working)
    # One text was the failed request's, one is the track's: two postings fit in the day.
    assert counts["embedded"] == 2
    with tenant_context(member.pk):
        calls = LlmCall.objects.filter(outcome="ok").order_by("id")
        assert [call.entity_id for call in calls] == [1, 2]
        assert calls[0].model == "text-embedding-3-large"
        assert calls[0].estimated_cost_usd is not None
        # Texts are counted against their own allowance, not against the model calls'.
        assert calls[0].input_tokens == 10


def test_the_task_ranks_everyone_but_the_guest_and_says_whose_settings_are_broken(
    member, company, make_user, caplog
):
    broken, guest = make_user(), make_user(role=Role.DEMO)
    for user in (member, broken, guest):
        _follow(user, company)
    _posting(company)
    with tenant_context(broken.pk):
        Profile.objects.create(soft={"weights": {"vibes": 10}})

    with caplog.at_level(logging.WARNING, logger="apps.ranking.tasks"):
        rank_everyone()
    run = TaskRun.objects.get(name="ranking.rank")
    assert run.counts == {
        "users": 1, "invalid_settings": 1, "postings": 1, "eliminated": 0, "no_embedder": 1,
        "embedded": 0,
        # No gateway in this test: the one posting waits, marked as not evaluated.
        "judged": 0, "not_evaluated": 1,
    }  # fmt: skip
    assert len(_scores(member)) == 1
    # An unknown weight is an error for that person, not a quiet fall back to the defaults.
    assert _scores(broken) == {}
    assert "ranking settings are invalid" in caplog.text
    assert _scores(guest) == {}
