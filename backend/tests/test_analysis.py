"""Posting analysis: an application's posting read against the bank, with coverage and gaps."""

from __future__ import annotations

from datetime import date

import pytest

from apps.accounts.models import Role
from apps.applications.models import Application
from apps.cv.analysis import guess_language
from apps.llm import gateway as gateway_module
from apps.llm.gateway import GatewayResult
from apps.llm.models import CallOutcome
from apps.profiles.models import Track
from apps.ranking.extraction import Extracted
from apps.tenancy.context import tenant_context
from tests.ranking_fixtures import TEXT, make_posting, rank_and_judge

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("no_waiting")]

JSON = "application/json"


@pytest.fixture
def client(person, client_for):
    return client_for(person)


def _application(user, description=TEXT, **snapshot) -> Application:
    with tenant_context(user.pk):
        return Application.objects.create(
            company_name="Example Corp",
            role_title="Data Analyst",
            last_activity_at=date(2026, 11, 20),
            posting_snapshot={"title": "Data Analyst", "description": description, **snapshot},
        )


def _analyse(client, on_commit, application, **body):
    with on_commit(execute=True):
        response = client.post(
            f"/api/applications/{application.pk}/analysis", data=body, content_type=JSON
        )
    return response


def test_a_captured_posting_is_read_and_judged_against_the_bank(
    client, person, gateway, django_capture_on_commit_callbacks
):
    application = _application(person)
    queued = _analyse(client, django_capture_on_commit_callbacks, application)
    assert queued.status_code == 202
    assert queued.json()["status"] == "pending"

    body = client.get(f"/api/applications/{application.pk}/analysis").json()
    assert body["status"] == "ready"
    assert body["requirements_from"] == "application"
    assert body["track_name"] == "Data analysis"
    assert body["language"] == "en"
    by_id = {requirement["id"]: requirement for requirement in body["requirements"]}
    assert by_id["r1"]["verdict"] == "met"
    assert [bullet["id"] for bullet in by_id["r1"]["bullets"]] == [person.sql_id]
    # Met on supervised evidence for a hands-on requirement: code says partial.
    assert by_id["r2"]["verdict"] == "partial"
    assert "evidence_level" in by_id["r2"]["flags"]
    assert by_id["r3"]["verdict"] == "missing"
    assert body["coverage_must"] == 0.75
    assert body["coverage_nice"] == 0.0
    assert body["gaps"] == []
    assert body["keywords_matched"] == ["SQL", "Power BI"]
    assert body["keywords_missing"] == []
    # One reading, one judging: both for this application, with the posting as data.
    assert gateway.requests[0].output is Extracted
    assert len(gateway.requests) == 2
    assert "<posting>" in gateway.requests[0].content


def test_a_posting_saved_from_the_feed_reuses_the_feeds_reading_and_verdicts(
    client, person, company, gateway, django_capture_on_commit_callbacks
):
    make_posting(company)
    rank_and_judge(person)
    (item,) = client.get("/api/feed?view=ranked").json()["items"]
    saved = client.post(f"/api/feed/{item['id']}/save").json()
    asked = len(gateway.requests)

    with tenant_context(person.pk):
        application = Application.objects.get(pk=saved["id"])
    _analyse(client, django_capture_on_commit_callbacks, application)
    body = client.get(f"/api/applications/{application.pk}/analysis").json()
    assert body["status"] == "ready"
    assert body["requirements_from"] == "catalog"
    assert len(gateway.requests) == asked
    assert body["coverage_must"] == 0.75


def test_a_gap_and_a_missing_keyword_are_named(
    client, person, gateway, django_capture_on_commit_callbacks
):
    from tests.ranking_fixtures import verdict

    gateway.verdict.requirements[0] = verdict("r1", "missing")
    gateway.extraction = gateway.extraction.model_copy(update={"stack": ["SQL", "Looker"]})
    text = TEXT.replace("in Power BI", "in Power BI and Looker")
    application = _application(person, description=text)
    _analyse(client, django_capture_on_commit_callbacks, application)
    body = client.get(f"/api/applications/{application.pk}/analysis").json()
    assert body["gaps"] == ["r1"]
    assert body["keywords_matched"] == ["SQL"]
    assert body["keywords_missing"] == ["Looker"]


def test_without_a_gateway_nothing_is_lost_and_it_says_why(
    client, person, monkeypatch, django_capture_on_commit_callbacks
):
    monkeypatch.setattr(gateway_module, "get_gateway", lambda: None)
    application = _application(person)
    _analyse(client, django_capture_on_commit_callbacks, application)
    body = client.get(f"/api/applications/{application.pk}/analysis").json()
    assert (body["status"], body["error"]) == ("not_evaluated", "unavailable")
    assert body["requirements"] == []


def test_a_refused_judging_keeps_the_requirements_that_were_read(
    client, person, gateway, django_capture_on_commit_callbacks
):
    gateway.verdict = GatewayResult(CallOutcome.REFUSED, error="refusal_other")
    application = _application(person)
    _analyse(client, django_capture_on_commit_callbacks, application)
    body = client.get(f"/api/applications/{application.pk}/analysis").json()
    assert (body["status"], body["error"]) == ("not_evaluated", "refused")
    assert [requirement["verdict"] for requirement in body["requirements"]] == ["unknown"] * 3
    assert body["coverage_must"] is None


def test_a_posting_with_no_text_is_not_sent_anywhere(
    client, person, gateway, django_capture_on_commit_callbacks
):
    application = _application(person, description="   ")
    _analyse(client, django_capture_on_commit_callbacks, application)
    body = client.get(f"/api/applications/{application.pk}/analysis").json()
    assert (body["status"], body["error"]) == ("not_evaluated", "no_text")
    assert gateway.requests == []


def test_a_text_that_asks_for_nothing_says_so_and_is_not_judged(
    client, person, gateway, django_capture_on_commit_callbacks
):
    closed = (
        "This job posting is no longer active. Please explore our current openings or join our "
        "talent network to be told about new roles at Example Corp."
    )
    gateway.extraction = gateway.extraction.model_copy(update={"requirements": [], "stack": []})
    application = _application(person, description=closed)
    _analyse(client, django_capture_on_commit_callbacks, application)
    body = client.get(f"/api/applications/{application.pk}/analysis").json()
    assert (body["status"], body["error"]) == ("not_evaluated", "no_requirements")
    assert body["requirements"] == []
    assert len(gateway.requests) == 1


def test_requirements_whose_quotes_are_not_in_the_text_say_so(
    client, person, gateway, django_capture_on_commit_callbacks
):
    application = _application(person, description="A posting that words everything otherwise.")
    _analyse(client, django_capture_on_commit_callbacks, application)
    body = client.get(f"/api/applications/{application.pk}/analysis").json()
    assert (body["status"], body["error"]) == ("not_evaluated", "quotes_not_found")
    assert len(gateway.requests) == 1


def test_an_analysis_needs_a_track_of_ones_own(client, person, django_capture_on_commit_callbacks):
    application = _application(person)
    assert (
        _analyse(
            client, django_capture_on_commit_callbacks, application, track_id=999999
        ).status_code
        == 404
    )
    with tenant_context(person.pk):
        Track.objects.all().delete()
    response = _analyse(client, django_capture_on_commit_callbacks, application)
    assert response.status_code == 409


def test_one_being_read_is_not_asked_for_twice(client, person):
    application = _application(person)
    # Without running the queued task, the analysis stays pending.
    first = client.post(f"/api/applications/{application.pk}/analysis", data={}, content_type=JSON)
    assert first.status_code == 202
    again = client.post(f"/api/applications/{application.pk}/analysis", data={}, content_type=JSON)
    assert again.status_code == 409


def test_the_guest_may_read_an_analysis_and_not_ask_for_one(make_user, client_for):
    guest = make_user(role=Role.DEMO)
    with tenant_context(guest.pk):
        Track.objects.create(name="Data analysis")
    application = _application(guest)
    client = client_for(guest)
    assert client.get(f"/api/applications/{application.pk}/analysis").status_code == 404
    response = client.post(
        f"/api/applications/{application.pk}/analysis", data={}, content_type=JSON
    )
    assert response.status_code == 403


def test_the_language_of_a_posting_is_guessed_from_its_small_words():
    french = (
        "Nous recherchons un analyste de données pour notre équipe à Montréal. Vous travaillerez "
        "avec les équipes produit et la direction sur des tableaux de bord."
    )
    assert guess_language(french) == "fr"
    assert guess_language(TEXT) == "en"
    assert guess_language("Python, SQL") == ""
