"""Looking an office up on the company's own site with web search (ADR 0057)."""

from __future__ import annotations

import json
from decimal import Decimal

import httpx2
import pytest

from apps.companies.models import Company, CompanyOffice, LookupStatus, OfficeLookup
from apps.geo import tasks as geo_tasks
from apps.geo.web_lookup import checked_address, pages_found, site_domain
from apps.llm.gateway import Cited, GatewayResult, SearchAnswer, SearchResult, Usage
from apps.llm.models import CallOutcome, LlmCall
from apps.llm.rebuild import rebuild
from apps.llm.tasks import try_call
from apps.sources.http import PoliteClient
from apps.tenancy.context import tenant_context
from tests.ranking_fixtures import make_posting, rank_and_judge

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("no_waiting")]

JSON = "application/json"
PAGE = "https://example.com/contact"


def answer(text="ADDRESS: 100 Example Street, Toronto", cited=None, url=PAGE, results=()):
    cited = "Our Toronto office: 100 Example Street, Toronto, ON" if cited is None else cited
    return SearchAnswer(
        text=text,
        citations=[Cited(url=url, title="Contact", cited_text=cited)] if cited else [],
        results=[SearchResult(url=link, title=title) for link, title in results],
        searches=2,
    )


# --- What is kept of an answer


def test_a_company_site_is_a_bare_domain_or_nothing():
    def domain(site):
        return site_domain(Company(name="Example Corp", site=site))

    assert domain("https://www.Example.com/careers?x=1") == "example.com"
    assert domain("https://jobs.example.co.uk") == "jobs.example.co.uk"
    assert domain("") == ""
    assert domain("https://localhost:8000") == ""
    assert domain("https://192.168.0.1/") == ""
    assert domain("not a site") == ""


def test_an_address_is_kept_only_when_the_sites_own_words_show_it():
    def kept(found, city="Toronto"):
        checked = checked_address(found, "example.com", city)
        return checked.address if checked else None

    assert kept(answer()) == "100 Example Street, Toronto"
    checked = checked_address(answer(), "example.com", "Toronto")
    assert checked.page == PAGE
    assert checked.quote == "Our Toronto office: 100 Example Street, Toronto, ON"
    # Case, punctuation and quotation marks around the line do not matter.
    assert kept(answer("ADDRESS: “100 example street, TORONTO.”")) == "100 example street, TORONTO."
    # The last line that gives an address is the answer, after any words before it.
    assert kept(answer("Searching the site.\nADDRESS: 100 Example Street, Toronto")) is not None

    # Words the model wrote that the page does not have are not an address.
    assert kept(answer("ADDRESS: 200 Other Avenue, Toronto")) is None
    # A passage from another site, even one whose name contains the company's, is not its own.
    assert kept(answer(url="https://example.com.evil.test/contact")) is None
    assert kept(answer(url="https://notexample.com/contact")) is None
    assert kept(answer(url="https://careers.example.com/contact")) is not None, "a subdomain"
    assert kept(answer(url="javascript:alert(1)//example.com")) is None
    # No number, no citation, no address line, another city.
    assert kept(answer("ADDRESS: Example Tower, Toronto", cited="Example Tower, Toronto")) is None
    assert kept(answer(cited="")) is None
    assert kept(answer("NOT FOUND")) is None
    assert kept(answer(), city="Vancouver") is None


def test_the_pages_listed_are_the_sites_own_once_each():
    found = answer(
        "NOT FOUND",
        results=[
            (PAGE, "Contact"),
            ("https://example.com/careers", "Careers"),
            ("https://elsewhere.test/example", "Someone else"),
        ],
    )
    assert pages_found(found, "example.com") == [
        {"url": PAGE, "title": "Contact"},
        {"url": "https://example.com/careers", "title": "Careers"},
    ]


# --- Asking for one, and what the person sees


@pytest.fixture
def client(person, client_for):
    return client_for(person)


@pytest.fixture
def question(client, person, company, gateway):
    company.site = "https://www.example.com/careers"
    company.save()
    make_posting(company, workplace_type="hybrid")
    rank_and_judge(person)
    (asked,) = client.get("/api/reviews").json()
    return asked


def looking_up(gateway, result):
    """Has the fake gateway answer the lookup with ``result``, and the rest as before."""
    before = gateway.answer

    def answer_(request):
        if request.web_search is None:
            return before(request)
        if isinstance(result, GatewayResult):
            return result
        return GatewayResult(
            CallOutcome.OK,
            output=result,
            model="claude-opus-5-5",
            usage=Usage(2000, 40, web_search_requests=2),
        )

    gateway.answer = answer_


def look_up(client, question, capture):
    with capture(execute=True):
        return client.post(f"/api/reviews/{question['id']}/look-up")


def test_an_office_is_looked_up_on_the_site_when_asked_and_offered_to_be_checked(
    client, person, company, gateway, question, settings, monkeypatch,
    django_capture_on_commit_callbacks,
):  # fmt: skip
    assert (question["look_up_on"], question["lookup"]) == ("example.com", None)
    looking_up(gateway, answer())
    settings.GEOCODER = "nominatim"
    placed = {"lat": "43.6455", "lon": "-79.3810", "category": "office",
              "address": {"house_number": "100", "road": "Example Street"}}  # fmt: skip
    monkeypatch.setattr(
        geo_tasks,
        "PoliteClient",
        lambda: PoliteClient(
            transport=httpx2.MockTransport(lambda _r: httpx2.Response(200, json=[placed])),
            sleep=lambda _seconds: None,
        ),
    )

    response = look_up(client, question, django_capture_on_commit_callbacks)
    assert response.status_code == 202
    assert response.json()["status"] == "looking"

    # The one call carried the search, held to the company's site, and was told it as data.
    (sent,) = [request for request in gateway.requests if request.web_search is not None]
    assert sent.web_search.domains == ("example.com",)
    assert json.loads(sent.content) == {
        "company": "Example Corp",
        "site": "example.com",
        "city": "Toronto",
    }
    with tenant_context(person.pk):
        call = LlmCall.objects.get(task="office-finder")
        assert (call.entity_type, call.outcome) == ("office_lookup", CallOutcome.OK)
        # Two searches at a cent each, on top of the tokens.
        assert call.estimated_cost_usd == Decimal("0.028800")
        # What was sent can be shown again, exactly.
        assert rebuild(call).status == "identical"

    (asked,) = client.get("/api/reviews").json()
    assert asked["look_up_on"] == "", "looked up once, for everyone"
    found = asked["lookup"]
    assert {key: found[key] for key in ("status", "domain", "address", "page", "quote")} == {
        "status": "found",
        "domain": "example.com",
        "address": "100 Example Street, Toronto",
        "page": PAGE,
        "quote": "Our Toronto office: 100 Example Street, Toronto, ON",
    }
    assert (found["latitude"], found["longitude"]) == (43.6455, -79.381)
    # Nothing is the company's office until the person adds it.
    assert not CompanyOffice.objects.exists()
    assert client.post(f"/api/reviews/{question['id']}/look-up").status_code == 409

    office = {"address": found["address"], "city": "Toronto", "latitude": "43.6455",
              "longitude": "-79.381"}  # fmt: skip
    url = f"/api/reviews/{question['id']}/office"
    assert client.post(url, data=office, content_type=JSON).status_code == 204
    assert client.get("/api/reviews").json() == []


def test_a_lookup_that_checks_nothing_lists_the_sites_pages_and_is_not_asked_again(
    client, gateway, question, django_capture_on_commit_callbacks
):
    looking_up(
        gateway,
        answer(
            "ADDRESS: 200 Other Avenue, Toronto",
            results=[(PAGE, "Contact"), ("https://elsewhere.test/", "Elsewhere")],
        ),
    )
    assert look_up(client, question, django_capture_on_commit_callbacks).status_code == 202
    (asked,) = client.get("/api/reviews").json()
    lookup = asked["lookup"]
    assert (lookup["status"], lookup["address"], lookup["page"]) == ("nothing_found", "", "")
    assert lookup["pages"] == [{"url": PAGE, "title": "Contact"}]
    assert asked["look_up_on"] == ""


def test_a_lookup_that_did_not_run_leaves_the_question_and_may_be_asked_again(
    client, gateway, question, django_capture_on_commit_callbacks
):
    looking_up(gateway, GatewayResult(CallOutcome.ERROR, error="http_400"))
    look_up(client, question, django_capture_on_commit_callbacks)
    (asked,) = client.get("/api/reviews").json()
    assert (asked["lookup"]["status"], asked["lookup"]["outcome"]) == ("not_evaluated", "error")
    assert asked["look_up_on"] == "example.com"

    looking_up(gateway, answer())
    assert look_up(client, question, django_capture_on_commit_callbacks).status_code == 202
    (asked,) = client.get("/api/reviews").json()
    assert asked["lookup"]["status"] == "found"
    assert OfficeLookup.objects.count() == 1


def test_a_company_with_no_site_is_not_looked_up(client, person, company, gateway):
    make_posting(company, workplace_type="hybrid")
    rank_and_judge(person)
    (asked,) = client.get("/api/reviews").json()
    assert asked["look_up_on"] == ""
    response = client.post(f"/api/reviews/{asked['id']}/look-up")
    assert response.status_code == 409
    assert "no site" in response.json()["detail"]
    assert not OfficeLookup.objects.exists()


def test_a_trial_on_another_model_carries_the_same_search(
    client, person, gateway, question, django_capture_on_commit_callbacks
):
    looking_up(gateway, answer())
    look_up(client, question, django_capture_on_commit_callbacks)
    with tenant_context(person.pk):
        call = LlmCall.objects.get(task="office-finder")
    try_call(person.pk, call.pk, "candidate-haiku")
    trial = gateway.requests[-1]
    assert (trial.model, trial.web_search.domains) == ("candidate-haiku", ("example.com",))


def test_a_lookup_lost_with_its_worker_may_be_asked_again(client, company, gateway, question):
    from datetime import timedelta

    from django.utils import timezone

    OfficeLookup.objects.create(
        company=company, city="Toronto", domain="example.com", status=LookupStatus.LOOKING,
        requested_at=timezone.now() - timedelta(minutes=5),
    )  # fmt: skip
    (asked,) = client.get("/api/reviews").json()
    assert (asked["look_up_on"], asked["lookup"]["status"]) == ("", "looking")
    OfficeLookup.objects.update(requested_at=timezone.now() - timedelta(minutes=11))
    (asked,) = client.get("/api/reviews").json()
    assert asked["look_up_on"] == "example.com"
