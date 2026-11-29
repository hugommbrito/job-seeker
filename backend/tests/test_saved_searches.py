"""Saved searches: the aggregator's connector, running what is due, and who may see what."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx2
import pytest
from django.utils import timezone

from apps.accounts.models import Role
from apps.companies.models import Company
from apps.operations.models import TaskRun
from apps.postings.models import JobPosting
from apps.profiles.models import SavedSearch, SearchMatch
from apps.sources import breaker as breaker_module
from apps.sources import searching
from apps.sources.connectors.adzuna import Adzuna, SearchQuery, credentials
from apps.sources.connectors.base import FormatChanged
from apps.sources.connectors.greenhouse import Greenhouse
from apps.sources.http import PoliteClient
from apps.sources.ingest import store_reading
from apps.sources.linking import company_named, link_duplicates, name_key, title_key
from apps.sources.models import RunOutcome, SourceRun, SourceState
from apps.sources.tasks import run_saved_searches
from apps.tenancy.context import tenant_context

pytestmark = pytest.mark.django_db

FIXTURES = Path(__file__).parent / "fixtures" / "sources"
JSON = "application/json"


def fixture(name: str):
    return json.loads((FIXTURES / f"{name}.json").read_text())


def answering(answer, seen: list | None = None) -> PoliteClient:
    def handler(request):
        if seen is not None:
            seen.append(request)
        if isinstance(answer, httpx2.Response):
            return answer
        return httpx2.Response(200, json=answer(request) if callable(answer) else answer)

    return PoliteClient(transport=httpx2.MockTransport(handler), sleep=lambda _seconds: None)


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr(breaker_module, "wait_for", lambda _seconds: None)


@pytest.fixture
def keys(monkeypatch, settings):
    settings.ADZUNA_APP_ID = "app-id"
    monkeypatch.setenv("ADZUNA_APP_KEY", "app-key-secret")


@pytest.fixture
def member(make_user):
    return make_user()


@pytest.fixture
def client(member, client_for):
    return client_for(member)


def _search(client, **fields):
    body = {"name": "Analyst roles", "what": "data analyst", "where": "Toronto", **fields}
    return client.post("/api/searches", data=body, content_type=JSON)


# --- The connector


def test_adzuna_search(keys):
    seen = []
    page = Adzuna().search(
        SearchQuery("data analyst", "Toronto", 7), 2, answering(fixture("adzuna_search"), seen)
    )
    url = urlsplit(str(seen[0].url))
    assert url.path == "/v1/api/jobs/ca/search/2"
    sent = parse_qs(url.query)
    assert sent == {
        "app_id": ["app-id"],
        "app_key": ["app-key-secret"],
        "results_per_page": ["50"],
        "what": ["data analyst"],
        "where": ["Toronto"],
        "max_days_old": ["7"],
        "sort_by": ["date"],
        "content-type": ["application/json"],
    }

    senior, marketing, partiel = page.postings
    assert page.companies == ["Example Corp.", "Unlisted Retail Co", ""]
    assert page.more is False
    # The markup around matched words is not part of the title or the text.
    assert senior.title == "Senior Data Analyst"
    assert senior.description_text.startswith("Example Corp is hiring a Senior Data Analyst.")
    assert "R&D reporting" in senior.description_text
    assert senior.url.startswith("https://www.adzuna.ca/land/ad/5100000001")
    assert (senior.country, senior.region, senior.city) == ("Canada", "Ontario", "Toronto")
    assert senior.employment_type == "full_time"
    assert senior.published_at == datetime(2026, 11, 27, 14, 5, 11, tzinfo=UTC)
    assert (senior.salary_min, senior.salary_max) == (Decimal("95000"), Decimal("115000"))
    assert (senior.salary_currency, senior.salary_period) == ("CAD", "year")

    # A salary the aggregator estimated is not a fact about the posting.
    assert not marketing.has_salary
    assert marketing.employment_type == "contract"
    # An area that stops at the province names no town.
    assert (marketing.region, marketing.city) == ("Ontario", "")
    assert (partiel.city, partiel.employment_type) == ("Montréal", "part_time")
    assert not partiel.has_salary
    assert [entry.reason for entry in page.unparsable] == ["no id"]


def test_adzuna_without_its_keys_or_with_another_shape(monkeypatch, settings):
    assert credentials() is None
    settings.ADZUNA_APP_ID = "app-id"
    assert credentials() is None, "an id alone is not enough"
    monkeypatch.setenv("ADZUNA_APP_KEY", "k")
    assert credentials() == ("app-id", "k")
    with pytest.raises(FormatChanged):
        Adzuna().search(SearchQuery("x"), 1, answering({"exception": "AUTH_FAIL"}))


def test_a_full_page_says_there_may_be_more(keys):
    result = fixture("adzuna_search")["results"][0]
    full = {"results": [{**result, "id": str(number)} for number in range(50)]}
    assert Adzuna().search(SearchQuery("x"), 1, answering(full)).more is True


# --- Saving searches


def test_a_search_is_saved_edited_and_removed(client):
    listed = client.get("/api/searches").json()
    assert listed == {"available": False, "searches": []}

    created = _search(client)
    assert created.status_code == 201
    search = created.json()
    assert (search["what"], search["where"], search["max_days_old"]) == (
        "data analyst",
        "Toronto",
        14,
    )
    assert (search["matches"], search["last_run_at"], search["last_error"]) == (0, None, "")

    url = f"/api/searches/{search['id']}"
    paused = client.patch(url, data={"active": False, "name": None}, content_type=JSON).json()
    assert (paused["active"], paused["name"]) == (False, "Analyst roles")
    assert client.delete(url).status_code == 204
    assert client.get("/api/searches").json()["searches"] == []


def test_a_new_question_is_due_now_and_a_new_name_is_not(client, member):
    search = _search(client).json()
    url = f"/api/searches/{search['id']}"
    tomorrow = timezone.now() + timedelta(days=1)

    def due_at():
        with tenant_context(member.pk):
            return SavedSearch.objects.get().next_run_at

    def ran():
        with tenant_context(member.pk):
            SavedSearch.objects.update(next_run_at=tomorrow)

    ran()
    client.patch(url, data={"name": "Renamed"}, content_type=JSON)
    assert due_at() == tomorrow
    client.patch(url, data={"what": "data analyst"}, content_type=JSON)
    assert due_at() == tomorrow, "the same words are not a new question"
    client.patch(url, data={"what": "bi analyst"}, content_type=JSON)
    assert due_at() is None
    ran()
    client.patch(url, data={"active": False}, content_type=JSON)
    assert due_at() == tomorrow
    client.patch(url, data={"active": True}, content_type=JSON)
    assert due_at() is None


def test_bad_searches_and_too_many_are_refused(client):
    for fields in (
        {"name": ""},
        {"what": "x"},
        {"max_days_old": 0},
        {"max_days_old": 61},
        {"where": "w" * 101},
    ):
        assert _search(client, **fields).status_code == 422
    for number in range(10):
        assert _search(client, name=f"Search {number}").status_code == 201
    assert _search(client).status_code == 409


def test_another_users_searches_are_out_of_reach(client, make_user, client_for):
    other = client_for(make_user())
    theirs = _search(other).json()
    url = f"/api/searches/{theirs['id']}"
    assert client.patch(url, data={"name": "x"}, content_type=JSON).status_code == 404
    assert client.delete(url).status_code == 404
    assert client.get("/api/searches").json()["searches"] == []
    guest = client_for(make_user(role=Role.DEMO))
    assert _search(guest).status_code == 403
    assert guest.get("/api/searches").status_code == 200


# --- Running what is due


def test_a_due_search_fills_the_catalog_and_the_persons_matches(client, member, keys):
    assert client.get("/api/searches").json()["available"] is True
    _search(client)
    seen = []
    before = timezone.now()
    counts = searching.run_due_searches(answering(fixture("adzuna_search"), seen))
    assert counts == {"searches": 1, "ok": 1, "failed": 0, "waiting": 0, "requests": 1, "closed": 0}
    assert len(seen) == 1, "fewer results than a page: no second page is asked for"

    posting = JobPosting.objects.get(source_id="5100000001")
    assert (posting.source, posting.company, posting.company_name) == (
        "adzuna",
        None,
        "Example Corp.",
    )
    assert posting.description_is_snippet is True
    assert (posting.salary_min, posting.salary_origin) == (Decimal("95000.00"), "structured")
    assert JobPosting.objects.get(source_id="5100000002").salary_origin == "none"

    listed = client.get("/api/searches").json()["searches"][0]
    assert (listed["matches"], listed["last_error"]) == (3, "")
    assert listed["last_run_at"] is not None
    with tenant_context(member.pk):
        match = SearchMatch.objects.get(posting=posting)
        assert match.query == "data analyst"
        again = SavedSearch.objects.get().next_run_at
    assert timedelta(hours=24) <= again - before <= timedelta(hours=25, minutes=1)

    # What a person searched for is theirs: the shared record of the run names no question.
    run = SourceRun.objects.get()
    assert (run.source, run.board, run.outcome) == ("adzuna", "", RunOutcome.OK)
    assert run.counts == {"fetched": 3, "unparsable": 1}
    assert "analyst" not in json.dumps([run.board, run.error, run.counts, run.unparsable])

    # Not due again today; and the same results tomorrow make no second match.
    assert searching.run_due_searches(answering(fixture("adzuna_search"), seen))["searches"] == 0
    with tenant_context(member.pk):
        SavedSearch.objects.update(next_run_at=None)
    searching.run_due_searches(answering(fixture("adzuna_search"), seen))
    assert JobPosting.objects.count() == 3
    with tenant_context(member.pk):
        assert SearchMatch.objects.count() == 3
        assert SearchMatch.objects.get(posting=posting).last_matched_at > match.first_matched_at


def test_each_person_sees_only_what_their_own_search_found(client, keys, make_user, client_for):
    other_user = make_user()
    other = client_for(other_user)
    _search(client)
    _search(other, what="warehouse associate", where="")

    def by_question(request):
        asked = parse_qs(urlsplit(str(request.url)).query)["what"][0]
        results = fixture("adzuna_search")["results"]
        return {"results": results[:1] if asked == "data analyst" else results[2:3]}

    assert searching.run_due_searches(answering(by_question))["ok"] == 2
    assert JobPosting.objects.count() == 2, "the catalog is shared"
    with tenant_context(other_user.pk):
        theirs = list(SearchMatch.objects.values_list("posting__source_id", "query"))
    assert theirs == [("5100000003", "warehouse associate")]
    assert client.get("/api/searches").json()["searches"][0]["matches"] == 1


def test_nothing_runs_without_keys_and_the_guest_spends_nothing(client, make_user, client_for):
    _search(client)
    seen = []
    assert searching.run_due_searches(answering({}, seen)) == {"not_configured": 1}
    assert seen == []
    run_saved_searches()
    assert TaskRun.objects.get().counts == {"not_configured": 1, "alerts": 0}


def test_the_guests_searches_are_never_run(keys, make_user):
    guest = make_user(role=Role.DEMO)
    with tenant_context(guest.pk):
        SavedSearch.objects.create(name="Demo", what="data analyst")
    seen = []
    assert searching.run_due_searches(answering(fixture("adzuna_search"), seen))["searches"] == 0
    assert seen == []


def test_the_days_allowance_is_not_exceeded(client, member, keys, settings):
    settings.ADZUNA_MAX_REQUESTS_PER_DAY = 1
    _search(client, name="First")
    _search(client, name="Second", what="bi analyst")
    seen = []
    counts = searching.run_due_searches(answering(fixture("adzuna_search"), seen))
    assert (counts["searches"], counts["waiting"], counts["requests"]) == (1, 1, 1)
    assert len(seen) == 1
    # The one that waited is still due, and is asked once the day's count has room.
    with tenant_context(member.pk):
        assert SavedSearch.objects.get(name="Second").last_run_at is None
    assert searching.run_due_searches(answering(fixture("adzuna_search"), seen))["requests"] == 0
    SourceRun.objects.update(started_at=timezone.now() - timedelta(days=2))
    assert searching.run_due_searches(answering(fixture("adzuna_search"), seen))["ok"] == 1


def test_a_refusal_pauses_the_source_and_keeps_the_searches_due(client, member, keys):
    _search(client, name="First")
    _search(client, name="Second", what="bi analyst")
    seen = []
    counts = searching.run_due_searches(answering(httpx2.Response(429), seen))
    assert (counts["failed"], counts["waiting"]) == (1, 1)
    assert len(seen) == 1, "the second search is not sent to a source that just refused"
    state = SourceState.objects.get(source="adzuna")
    assert state.pause_reason == "http_429"
    with tenant_context(member.pk):
        first, second = SavedSearch.objects.order_by("id")
        assert (first.last_error, first.next_run_at) == ("http_429", state.paused_until)
        assert first.last_run_at is None
        assert second.last_error == ""
    # The key travels in the query string and must never reach a stored error.
    assert "app-key-secret" not in json.dumps(list(SourceRun.objects.values("board", "error")))


def test_a_failed_search_says_so_and_is_tried_again_tomorrow(client, member, keys):
    _search(client)
    counts = searching.run_due_searches(answering({"exception": "UNAUTHORISED"}))
    assert counts["failed"] == 1
    listed = client.get("/api/searches").json()["searches"][0]
    assert listed["last_error"] == "no results list"
    with tenant_context(member.pk):
        assert SavedSearch.objects.get().next_run_at > timezone.now() + timedelta(hours=23)


def test_what_no_search_returns_for_a_week_is_closed_while_the_source_answers(client, keys):
    _search(client)
    searching.run_due_searches(answering(fixture("adzuna_search")))
    long_ago = timezone.now() - searching.CLOSE_UNSEEN_AFTER - timedelta(hours=1)
    JobPosting.objects.filter(source_id="5100000003").update(last_seen_at=long_ago)

    # The source has not answered lately: its silence closes nothing.
    SourceRun.objects.update(started_at=timezone.now() - timedelta(days=3))
    assert searching.close_unseen(timezone.now()) == 0
    SourceRun.objects.update(started_at=timezone.now())
    assert searching.close_unseen(timezone.now()) == 1
    assert JobPosting.objects.get(source_id="5100000003").closed_at is not None
    assert JobPosting.objects.filter(closed_at__isnull=True).count() == 2


# --- The same company, the same job


def test_names_are_compared_without_their_legal_form():
    assert name_key("Example Corp.") == name_key("EXAMPLE") == "example"
    assert name_key("Société Générale Inc") == "societe generale"
    assert name_key("Co") == "co", "a name is never reduced to nothing"
    assert name_key("Example Labs") != name_key("Example")
    assert title_key("Senior Data Analyst (Hybrid)") == "senior data analyst hybrid"


def test_an_aggregators_posting_points_at_the_boards_own(client, keys):
    company = Company.objects.create(
        name="Example Corp", ats_type="greenhouse", ats_slug="examplecorp"
    )
    Company.objects.create(name="Example Labs", ats_type="ashby", ats_slug="examplelabs")
    assert company_named("Example Corp.") == company
    # The legal form is not part of the name; another word is.
    assert company_named("example") == company
    assert company_named("Example Analytics") is None
    assert company_named("") is None

    board = json.loads((FIXTURES / "greenhouse_board.json").read_text())
    reading = Greenhouse().read_board("examplecorp", answering(board))
    store_reading(company, "greenhouse", reading, timezone.now())

    _search(client)
    searching.run_due_searches(answering(fixture("adzuna_search")))
    repeat = JobPosting.objects.get(source_id="5100000001")
    original = JobPosting.objects.get(source="greenhouse", source_id="4011001")
    # Recognised by name, and pointed at the board's posting, which has the whole text.
    assert repeat.company == company
    assert repeat.canonical_posting == original
    assert original.canonical_posting is None
    assert JobPosting.objects.count() == 6, "rows are never merged"
    # A posting of a company not in the catalog is left as it came.
    assert JobPosting.objects.get(source_id="5100000002").company is None
    assert link_duplicates(company) == 0, "linked once"


def test_one_title_open_in_two_places_is_told_apart_by_the_place_or_not_at_all():
    company = Company.objects.create(name="Example Corp", ats_type="lever", ats_slug="examplecorp")
    now = timezone.now()

    def posting(source, source_id, location, **fields):
        return JobPosting.objects.create(
            source=source, source_id=source_id, company=company, title="Data Analyst",
            location_text=location, first_seen_at=now, last_seen_at=now, **fields,
        )  # fmt: skip

    toronto = posting("lever", "1", "Toronto, ON")
    posting("lever", "2", "Vancouver, BC")
    in_toronto = posting("adzuna", "3", "Toronto, Ontario", city="Toronto")
    somewhere = posting("adzuna", "4", "Canada")
    assert link_duplicates(company) == 1
    in_toronto.refresh_from_db()
    somewhere.refresh_from_db()
    assert in_toronto.canonical_posting == toronto
    # Which of the two it repeats cannot be known, so it is linked to neither.
    assert somewhere.canonical_posting is None
