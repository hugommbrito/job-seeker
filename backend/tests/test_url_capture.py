"""Capturing a posting from its address: the guarded fetch, what a page yields, and the flow."""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import httpx2
import pytest

from apps.accounts.models import Role
from apps.llm import gateway as gateway_module
from apps.llm.gateway import GatewayResult, Usage
from apps.llm.models import CallOutcome
from apps.postings import tasks as posting_tasks
from apps.postings.extraction import empty_proposal, with_structured
from apps.postings.fetching import MAX_BYTES, FetchRefused, GuardedFetcher, is_public
from apps.postings.models import UserPosting
from apps.postings.pages import read_page
from apps.postings.url_capture import CaptureFailed, capture, refusal
from apps.sources import breaker as breaker_module
from apps.sources.connectors.ashby import Ashby
from apps.sources.connectors.greenhouse import Greenhouse
from apps.sources.connectors.lever import Lever
from apps.sources.http import PoliteClient, SourceHttpError
from apps.sources.models import SourceRun
from apps.tenancy.context import tenant_context
from tests.fakes import FakeGateway
from tests.test_captures import reading

pytestmark = pytest.mark.django_db

FIXTURES = Path(__file__).parent / "fixtures" / "sources"
JSON = "application/json"
PUBLIC, PRIVATE = "93.184.216.34", "10.0.0.5"


def fixture(name: str):
    return json.loads((FIXTURES / f"{name}.json").read_text())


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr(breaker_module, "wait_for", lambda _seconds: None)


def fetcher(
    pages: dict[str, httpx2.Response], names: dict[str, list[str]] | None = None, seen=None
):
    """A guarded fetcher over a made-up internet: ``pages`` by host, ``names`` by host."""
    names = names or {}

    def handler(request):
        if seen is not None:
            seen.append(request)
        return pages[request.headers["host"]]

    def resolver(host):
        return names.get(host, [PUBLIC])

    return GuardedFetcher(transport=httpx2.MockTransport(handler), resolver=resolver)


def html(body: str, **headers) -> httpx2.Response:
    return httpx2.Response(
        200, text=body, headers={"content-type": "text/html; charset=utf-8", **headers}
    )


POSTING_PAGE = (
    "<html><head><title>Data Analyst at Example Corp</title></head><body><nav>Home</nav>"
    + "<p>"
    + "Example Corp is hiring a data analyst in Toronto. " * 10
    + "</p></body></html>"
)

STRUCTURED = {
    "@context": "https://schema.org",
    "@type": "JobPosting",
    "title": "Data Analyst",
    "description": (
        "&lt;p&gt;Build the weekly report.&lt;/p&gt;&lt;ul&gt;&lt;li&gt;SQL&lt;/li&gt;&lt;/ul&gt;"
    ),
    "hiringOrganization": {"@type": "Organization", "name": "Example Corp"},
    "jobLocation": {
        "@type": "Place",
        "address": {
            "streetAddress": "100 Example Street",
            "addressLocality": "Toronto",
            "addressRegion": "ON",
            "addressCountry": {"@type": "Country", "name": "CA"},
        },
    },
    "employmentType": ["FULL_TIME"],
    "baseSalary": {
        "@type": "MonetaryAmount",
        "currency": "CAD",
        "value": {
            "@type": "QuantitativeValue",
            "minValue": 80000,
            "maxValue": 95000,
            "unitText": "YEAR",
        },
    },
    "validThrough": "2027-01-31T00:00:00Z",
}


def structured_page(data=STRUCTURED) -> str:
    return (
        "<html><head><title>Careers</title>"
        f'<script type="application/ld+json">{json.dumps(data)}</script>'
        "</head><body><div id=app></div></body></html>"
    )


# --- The guarded fetch


@pytest.mark.parametrize(
    ("address", "public"),
    [
        ("93.184.216.34", True),
        ("2606:2800:220:1:248:1893:25c8:1946", True),
        ("127.0.0.1", False),
        ("10.0.0.5", False),
        ("172.16.0.1", False),
        ("192.168.1.10", False),
        ("169.254.169.254", False),
        ("100.64.0.1", False),
        ("0.0.0.0", False),  # noqa: S104
        ("::1", False),
        ("fd00::1", False),
        ("fe80::1", False),
        ("::ffff:10.0.0.5", False),
        ("224.0.0.1", False),
        ("not an address", False),
    ],
)
def test_only_addresses_on_the_open_internet_are_public(address, public):
    assert is_public(address) is public


def test_a_page_is_fetched_from_the_address_that_was_checked():
    seen = []
    page = fetcher({"jobs.example.org": html(POSTING_PAGE)}, seen=seen).get(
        "https://jobs.example.org/careers/42?ref=x"
    )
    assert page.url == "https://jobs.example.org/careers/42?ref=x"
    assert "hiring a data analyst" in page.text
    sent = seen[0]
    # The connection goes to the address that was resolved and checked, not to the name again,
    # while the name is still what is presented and what the certificate is checked against.
    assert str(sent.url) == f"https://{PUBLIC}/careers/42?ref=x"
    assert sent.headers["host"] == "jobs.example.org"
    assert sent.extensions["sni_hostname"] == "jobs.example.org"
    assert sent.headers["user-agent"].startswith("job-seeker/")


@pytest.mark.parametrize(
    ("url", "names", "reason"),
    [
        ("http://jobs.example.org/42", {}, "not_https"),
        ("ftp://jobs.example.org/42", {}, "not_https"),
        ("https://user:pass@jobs.example.org/42", {}, "not_https"),
        ("https://jobs.example.org:8443/42", {}, "not_https"),
        ("https://jobs.example.org/42", {"jobs.example.org": [PRIVATE]}, "not_public"),
        # A name that resolves to a public address and an internal one is trusted for neither.
        ("https://jobs.example.org/42", {"jobs.example.org": [PUBLIC, "127.0.0.1"]}, "not_public"),
        ("https://jobs.example.org/42", {"jobs.example.org": []}, "not_public"),
        (
            "https://169.254.169.254/latest/meta-data",
            {"169.254.169.254": ["169.254.169.254"]},
            "not_public",
        ),
        ("https://www.linkedin.com/jobs/view/1", {}, "paste_only"),
        ("https://ca.indeed.com/viewjob?jk=1", {}, "paste_only"),
    ],
)
def test_what_may_not_be_fetched_is_refused_before_any_request(url, names, reason):
    seen = []
    with pytest.raises(FetchRefused) as refused:
        fetcher({}, names, seen).get(url)
    assert refused.value.reason == reason
    assert seen == [], "nothing was asked"


def test_every_redirect_is_checked_like_the_first_address():
    def to(location):
        return httpx2.Response(302, headers={"location": location})

    # A public page that redirects inward: the classic way in.
    seen = []
    inward = fetcher(
        {"jobs.example.org": to("https://internal.example.org/admin")},
        {"internal.example.org": [PRIVATE]},
        seen,
    )
    with pytest.raises(FetchRefused) as refused:
        inward.get("https://jobs.example.org/42")
    assert refused.value.reason == "not_public"
    assert len(seen) == 1, "the internal address was never asked"

    for location, reason in (
        ("http://jobs.example.org/plain", "not_https"),
        ("https://www.linkedin.com/jobs/view/1", "paste_only"),
        ("", "bad_redirect"),
    ):
        with pytest.raises(FetchRefused) as refused:
            fetcher({"jobs.example.org": to(location)}).get("https://jobs.example.org/42")
        assert refused.value.reason == reason

    # A relative redirect is followed, and a chain is followed only so far.
    pages = {"jobs.example.org": to("/moved"), "other.example.org": html(POSTING_PAGE)}
    with pytest.raises(FetchRefused) as endless:
        fetcher(pages).get("https://jobs.example.org/42")
    assert endless.value.reason == "too_many_redirects"
    onward = {**pages, "jobs.example.org": to("https://other.example.org/42")}
    assert fetcher(onward).get("https://jobs.example.org/42").url == "https://other.example.org/42"


@pytest.mark.parametrize(
    ("response", "reason"),
    [
        (httpx2.Response(403), "site_refused"),
        (httpx2.Response(429), "site_refused"),
        (httpx2.Response(404), "http_404"),
        (httpx2.Response(500), "http_500"),
        (
            httpx2.Response(200, content=b"%PDF-1.7", headers={"content-type": "application/pdf"}),
            "not_a_page",
        ),
        (html("x" * (MAX_BYTES + 1)), "too_large"),
    ],
)
def test_an_answer_that_is_not_a_page_is_not_kept(response, reason):
    seen = []
    with pytest.raises(FetchRefused) as refused:
        fetcher({"jobs.example.org": response}, seen=seen).get("https://jobs.example.org/42")
    assert refused.value.reason == reason
    assert len(seen) == 1, "asked once: a refusal is taken as an answer"


# --- What a page yields


def test_a_page_that_describes_its_posting_is_read_from_that_description():
    captured = read_page(structured_page())
    assert captured.title == "Data Analyst"
    assert captured.company_name == "Example Corp"
    # A street address, which is what the commute needs and a city name is not.
    assert captured.location_text == "100 Example Street, Toronto, ON, CA"
    assert captured.description_text == "Build the weekly report.\n\nSQL"
    assert captured.employment_type == "full_time"
    assert (captured.salary_min, captured.salary_max) == (Decimal("80000"), Decimal("95000"))
    assert (captured.salary_currency, captured.salary_period) == ("CAD", "year")
    assert captured.application_deadline == date(2027, 1, 31)
    assert captured.workplace_type == "unknown"

    remote = {
        **STRUCTURED,
        "jobLocationType": "TELECOMMUTE",
        "baseSalary": {"currency": "CAD", "value": 50},
    }
    in_a_graph = {"@graph": [{"@type": "WebSite"}, remote]}
    captured = read_page(structured_page(in_a_graph))
    assert captured.workplace_type == "remote"
    assert (captured.salary_min, captured.salary_max, captured.salary_period) == (
        Decimal("50"),
        Decimal("50"),
        "unknown",
    )


def test_a_page_without_one_is_read_as_text_and_an_empty_one_is_not_read():
    captured = read_page(POSTING_PAGE)
    assert captured.title == "Data Analyst at Example Corp"
    assert captured.description_text.startswith("Home\n\nExample Corp is hiring")
    assert (captured.company_name, captured.salary_min) == ("", None)
    # A page that draws itself with scripts, or a broken block of data: nothing to read.
    assert (
        read_page("<html><body><div id=app></div><script>render()</script></body></html>") is None
    )
    broken = '<script type="application/ld+json">{not json</script>' + POSTING_PAGE
    assert read_page(broken).title == "Data Analyst at Example Corp"


# --- One posting from a board


def polite(routes: dict[str, object], seen: list | None = None) -> PoliteClient:
    def handler(request):
        if seen is not None:
            seen.append(str(request.url))
        answer = routes[request.url.path]
        return answer if isinstance(answer, httpx2.Response) else httpx2.Response(200, json=answer)

    return PoliteClient(transport=httpx2.MockTransport(handler), sleep=lambda _seconds: None)


def test_greenhouse_posting_brings_what_only_its_own_request_tells():
    seen = []
    http = polite({"/v1/boards/examplecorp/jobs/4011001": fixture("greenhouse_job")}, seen)
    detail = Greenhouse().read_posting("examplecorp", "4011001", http)
    assert seen == [
        "https://boards-api.greenhouse.io/v1/boards/examplecorp/jobs/4011001?pay_transparency=true"
    ]
    posting = detail.posting
    assert (detail.company_name, detail.application_deadline) == ("Example Corp", date(2027, 1, 15))
    # The pay range arrives in cents, and its size says it is a year's pay.
    assert (posting.salary_min, posting.salary_max) == (Decimal("95000"), Decimal("115000"))
    assert (posting.salary_currency, posting.salary_period) == ("CAD", "year")
    assert detail.ai_screening == "yes"
    assert "existing vacancy" in posting.description_text

    # Several ranges are for several places: choosing one would be a guess.
    several = fixture("greenhouse_job")
    several["pay_input_ranges"] *= 2
    several["include_ai_disclaimer"] = False
    detail = Greenhouse().read_posting(
        "examplecorp", "4011001", polite({"/v1/boards/examplecorp/jobs/4011001": several})
    )
    assert not detail.posting.has_salary
    assert detail.ai_screening == "unknown", "no notice here is not a statement that none is used"


def test_lever_and_ashby_postings():
    lever = fixture("lever_board")[0]
    detail = Lever().read_posting(
        "exampleretail", lever["id"], polite({f"/v0/postings/exampleretail/{lever['id']}": lever})
    )
    assert detail.posting.title == "Product Operations Specialist"
    assert detail.company_name == ""

    board = polite({"/posting-api/job-board/examplelabs": fixture("ashby_board")})
    found = Ashby().read_posting("examplelabs", "0f0e0d0c-0000-4000-8000-000000000001", board)
    assert found.posting.title == "Machine Learning Engineer"
    with pytest.raises(SourceHttpError) as missing:
        Ashby().read_posting("examplelabs", "no-such-posting", board)
    assert missing.value.reason == "http_404"


def test_an_address_is_sent_to_the_right_reader():
    assert refusal("https://jobs.example.org/42") is None
    assert refusal("http://jobs.example.org/42") == "not_https"
    assert refusal("https://www.linkedin.com/jobs/view/1") == "paste_only"
    assert refusal("https://jobs.lever.co/exampleretail") == "board_not_posting"
    assert refusal("https://jobs.lever.co/exampleretail/abc") is None

    job = fixture("greenhouse_job")
    http = polite(
        {
            "/v1/boards/examplecorp/jobs/4011001": job,
            "/v1/boards/examplecorp/jobs/1": httpx2.Response(404),
        }
    )
    nowhere = fetcher({})
    captured = capture("https://boards.greenhouse.io/examplecorp/jobs/4011001", http, nowhere)
    assert (captured.title, captured.company_name) == ("Senior Data Analyst", "Example Corp")
    assert captured.raw["requisition_id"] == "R-101"
    with pytest.raises(CaptureFailed) as missing:
        capture("https://boards.greenhouse.io/examplecorp/jobs/1", http, nowhere)
    assert missing.value.reason == "not_found"
    # Nothing a person captures is written to a shared table, the board's name included.
    assert not SourceRun.objects.exists()

    elsewhere = fetcher({"jobs.example.org": html(structured_page())})
    assert capture("https://jobs.example.org/42", http, elsewhere).company_name == "Example Corp"
    empty = fetcher({"jobs.example.org": html("<html><body></body></html>")})
    with pytest.raises(CaptureFailed) as nothing:
        capture("https://jobs.example.org/42", http, empty)
    assert nothing.value.reason == "no_text"


# --- What the source states wins over what was read


class _Row:
    title = "Senior Data Analyst"
    company_name = "Example Corp"
    location_text = ""
    workplace_type = "unknown"
    employment_type = "full_time"
    ai_screening = "yes"
    application_deadline = date(2027, 1, 15)
    salary_origin = "structured"
    salary_min = Decimal("95000.00")
    salary_max = Decimal("115000.00")
    salary_currency = "CAD"
    salary_period = "year"


def test_structured_fields_win_and_a_disagreement_is_flagged():
    read = {
        **empty_proposal(),
        "title": "senior data analyst",
        "company": "Example Analytics Inc.",
        "location": "Toronto, ON",
        "salary_min": 90000.0,
        "salary_max": 115000.0,
        "ai_screening": "no",
    }
    merged = with_structured(read, _Row())
    assert merged["company"] == "Example Corp"
    assert merged["location"] == "Toronto, ON", "what the source did not state is left as read"
    assert (merged["salary_min"], merged["salary_max"]) == (95000.0, 115000.0)
    assert merged["application_deadline"] == "2027-01-15"
    assert merged["employment_type"] == "full_time"
    # The same title in other capitals is not a disagreement; the rest are, and are named.
    assert merged["conflicts"] == ["ai_screening", "company", "salary"]

    alone = with_structured(None, _Row())
    assert (alone["title"], alone["conflicts"], alone["issues"]) == ("Senior Data Analyst", [], [])


# --- The flow through the API


@pytest.fixture
def member(make_user):
    return make_user()


@pytest.fixture
def client(member, client_for):
    return client_for(member)


@pytest.fixture
def internet(monkeypatch):
    """What the worker would reach: a board's API and one careers page."""
    routes = {"/v1/boards/examplecorp/jobs/4011001": fixture("greenhouse_job")}
    pages = {"jobs.example.org": html(structured_page())}
    monkeypatch.setattr(posting_tasks, "PoliteClient", lambda: polite(routes))
    monkeypatch.setattr(posting_tasks, "GuardedFetcher", lambda: fetcher(pages))
    return pages


def _capture(client, on_commit, url, **extra):
    with on_commit(execute=True):
        return client.post("/api/captures", data={"url": url, **extra}, content_type=JSON)


def test_a_board_posting_is_captured_from_its_address(
    client, member, internet, monkeypatch, django_capture_on_commit_callbacks
):
    fake = FakeGateway()
    fake.answer = lambda _request: GatewayResult(
        CallOutcome.OK,
        output=reading(
            title_quote="Senior Data Analyst",
            company="Example Corp",
            company_quote="Example Corp",
            location=None,
            location_quote="",
            workplace_type="unknown",
            workplace_quote="",
            salary_min=None,
            salary_max=None,
            salary_currency=None,
            salary_period="unknown",
            salary_quote="",
            application_deadline=None,
            deadline_quote="",
            ai_screening="unknown",
            ai_screening_quote="",
            existing_vacancy_quote="This posting is for an existing vacancy.",
        ),
        usage=Usage(1000, 200),
    )
    monkeypatch.setattr(gateway_module, "get_gateway", lambda: fake)

    url = "https://boards.greenhouse.io/examplecorp/jobs/4011001"
    created = _capture(client, django_capture_on_commit_callbacks, url)
    assert created.status_code == 201
    assert (created.json()["source"], created.json()["extraction_status"]) == ("url", "pending")

    record = client.get(f"/api/captures/{created.json()['id']}").json()
    assert record["extraction_status"] == "extracted"
    assert "Example Corp is hiring" in record["description_text"]
    proposal = record["proposal"]
    # From the source's own fields, which the text did not state...
    assert (proposal["salary_min"], proposal["salary_max"], proposal["salary_currency"]) == (
        95000.0,
        115000.0,
        "CAD",
    )
    assert (proposal["application_deadline"], proposal["ai_screening"]) == ("2027-01-15", "yes")
    # ...and from the text, which the source's fields did not.
    assert proposal["existing_vacancy"] == "yes"
    assert proposal["conflicts"] == []
    # The model was given the posting's text, fetched by the worker.
    assert "5+ years of SQL" in fake.requests[0].content
    with tenant_context(member.pk):
        stored = UserPosting.objects.get()
        assert (stored.salary_origin, stored.raw["requisition_id"]) == ("structured", "R-101")


def test_any_other_page_is_captured_and_reviewable_without_a_model(
    client, internet, monkeypatch, django_capture_on_commit_callbacks
):
    monkeypatch.setattr(gateway_module, "get_gateway", lambda: None)
    created = _capture(client, django_capture_on_commit_callbacks, "https://jobs.example.org/42")
    record = client.get(f"/api/captures/{created.json()['id']}").json()
    assert (record["extraction_status"], record["extraction_error"]) == (
        "not_evaluated",
        "unavailable",
    )
    # No model, and still what the page itself stated is there to review and save.
    proposal = record["proposal"]
    assert (proposal["title"], proposal["company"]) == ("Data Analyst", "Example Corp")
    assert proposal["location"] == "100 Example Street, Toronto, ON, CA"
    assert (proposal["salary_min"], proposal["salary_period"]) == (80000.0, "year")
    saved = client.post(
        f"/api/captures/{record['id']}/save",
        data={"title": proposal["title"], "company_name": proposal["company"]},
        content_type=JSON,
    )
    assert saved.status_code == 201
    assert saved.json()["posting_url"] == "https://jobs.example.org/42"
    assert saved.json()["posting_snapshot"]["source"] == "url"


def test_an_address_that_cannot_be_read_says_what_to_do(
    client, internet, django_capture_on_commit_callbacks
):
    for url, words in (
        ("https://www.linkedin.com/jobs/view/1", "copy its text and paste"),
        ("https://ca.indeed.com/viewjob?jk=1", "copy its text and paste"),
        ("http://jobs.example.org/42", "Only https"),
        ("https://jobs.ashbyhq.com/examplelabs", "whole job board"),
    ):
        refused = _capture(client, django_capture_on_commit_callbacks, url)
        assert refused.status_code == 422
        assert words in refused.json()["detail"]
    assert client.post("/api/captures", data={}, content_type=JSON).status_code == 422
    assert client.get("/api/captures").json() == []

    # Refused by the site itself, found only once the worker asked: the capture says why, and
    # can be tried again.
    internet["jobs.example.org"] = httpx2.Response(403)
    created = _capture(client, django_capture_on_commit_callbacks, "https://jobs.example.org/42")
    record = client.get(f"/api/captures/{created.json()['id']}").json()
    assert (record["extraction_status"], record["extraction_error"]) == (
        "not_evaluated",
        "site_refused",
    )
    assert (record["description_text"], record["proposal"]) == ("", None)
    internet["jobs.example.org"] = html(structured_page())
    with django_capture_on_commit_callbacks(execute=True):
        client.post(f"/api/captures/{record['id']}/extract")
    assert client.get(f"/api/captures/{record['id']}").json()["proposal"]["title"] == "Data Analyst"


def test_a_page_too_long_to_be_one_posting_is_not_cut(
    client, internet, django_capture_on_commit_callbacks
):
    internet["jobs.example.org"] = html("<p>" + "word " * 20_000 + "</p>")
    created = _capture(client, django_capture_on_commit_callbacks, "https://jobs.example.org/42")
    record = client.get(f"/api/captures/{created.json()['id']}").json()
    assert (record["extraction_error"], record["description_text"]) == ("too_long", "")


def test_nothing_is_fetched_for_the_guest(
    make_user, client_for, internet, django_capture_on_commit_callbacks
):
    guest_user = make_user(role=Role.DEMO)
    guest = client_for(guest_user)
    assert (
        _capture(
            guest, django_capture_on_commit_callbacks, "https://jobs.example.org/42"
        ).status_code
        == 403
    )
    # Past the route, the task refuses too.
    with tenant_context(guest_user.pk):
        row = UserPosting.objects.create(source="url", url="https://jobs.example.org/42")
    posting_tasks.fetch_capture(guest_user.pk, row.pk)
    with tenant_context(guest_user.pk):
        row.refresh_from_db()
        assert (row.extraction_error, row.description_text) == ("denied", "")
