"""What the ranking's tests share: a small world with a company, a person who follows it, an
experience bank, and a model gateway that answers faithfully unless a test says otherwise.

Loaded as a pytest plugin from conftest.py, so the fixtures here are available to every test
without being imported, and the plain helpers are imported by name where they are used.
"""

from __future__ import annotations

from pathlib import Path

import httpx2
import pytest
from django.utils import timezone

from apps.companies.models import Company
from apps.experience import bank
from apps.llm import gateway as gateway_module
from apps.llm.gateway import GatewayResult, Usage
from apps.llm.models import CallOutcome
from apps.postings.models import JobPosting
from apps.postings.services import content_hash
from apps.profiles.models import Track, Watch
from apps.ranking import judging, pipeline
from apps.ranking.extraction import Extracted, Requirement
from apps.ranking.judging import FitVerdict, RequirementVerdict
from apps.ranking.models import PostingScore
from apps.sources import breaker as breaker_module
from apps.sources.http import PoliteClient
from apps.tenancy.context import tenant_context
from tests.fakes import FakeGateway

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


@pytest.fixture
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
        "years_max": None,
        "years_max_quote": "",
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


def make_posting(company, text=TEXT, **fields):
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
        role="same",
        role_quote="Data Analyst",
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


def rank_and_judge(user):
    pipeline.rank(user.pk, None)
    return judging.judge(user.pk, nowhere())


def score_of(user, posting):
    with tenant_context(user.pk):
        return PostingScore.objects.get(posting=posting)
