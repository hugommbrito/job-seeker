"""The sources: polite HTTP, the breaker, the three board connectors, and what a reading does.

Every network call is replaced by a mock transport serving synthetic boards from
tests/fixtures/sources, shaped as each source documents its answer.
"""

from __future__ import annotations

import io
import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import httpx2
import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.utils import timezone

from apps.accounts.models import Role
from apps.companies.models import AtsType, Company
from apps.notifications.models import Notification
from apps.operations.tasks import SOURCE_RUN_RETENTION, housekeeping
from apps.postings.models import JobPosting
from apps.sources import breaker as breaker_module
from apps.sources import polling
from apps.sources.breaker import (
    FAILING_COOLDOWN,
    MAX_WAIT,
    REFUSED_COOLDOWN,
    Breaker,
    SourcePaused,
)
from apps.sources.connectors import BOARD_SOURCES
from apps.sources.connectors.ashby import Ashby
from apps.sources.connectors.base import FormatChanged
from apps.sources.connectors.greenhouse import Greenhouse, workplace_from_location
from apps.sources.connectors.lever import Lever
from apps.sources.http import PoliteClient, RateLimited, SourceHttpError, redacted
from apps.sources.ingest import CLOSE_AFTER_MISSED, store_reading
from apps.sources.models import RunKind, RunOutcome, Source, SourceRun, SourceState
from apps.sources.text import html_to_text
from apps.tenancy.context import tenant_context

pytestmark = pytest.mark.django_db

FIXTURES = Path(__file__).parent / "fixtures" / "sources"


def fixture(name: str):
    return json.loads((FIXTURES / f"{name}_board.json").read_text())


def client(handler, sleeps: list[float] | None = None) -> PoliteClient:
    record = sleeps if sleeps is not None else []
    return PoliteClient(transport=httpx2.MockTransport(handler), sleep=record.append)


def serving(payload, seen: list | None = None) -> PoliteClient:
    def handler(request):
        if seen is not None:
            seen.append(request)
        return httpx2.Response(200, json=payload)

    return client(handler)


@pytest.fixture(autouse=True)
def waits(monkeypatch):
    """Every wait the breaker would make, recorded instead of slept."""
    recorded: list[float] = []
    monkeypatch.setattr(breaker_module, "wait_for", recorded.append)
    return recorded


# --- Text


def test_an_escaped_body_is_decoded_before_its_tags_are_stripped():
    escaped = (
        "&lt;p&gt;Hiring a &lt;b&gt;Data Analyst&lt;/b&gt;.&lt;/p&gt;"
        "&lt;ul&gt;&lt;li&gt;R&amp;amp;D&lt;/li&gt;&lt;/ul&gt;"
    )
    assert html_to_text(escaped, escaped=True) == "Hiring a Data Analyst.\n\nR&D"
    # Not escaped, the same call would leave every tag in the text: only the source knows.
    assert "<p>" in html_to_text(escaped)


def test_blocks_become_lines_and_scripts_are_not_text():
    markup = (
        "<div>Requirements</div><ul><li>Python</li><li>No relocation</li></ul>"
        "<script>alert(1)</script><style>p{}</style><p>Apply&nbsp;by <b>Friday</b></p>"
    )
    assert html_to_text(markup) == "Requirements\n\nPython\n\nNo relocation\n\nApply by Friday"
    assert html_to_text("") == ""


# --- Polite HTTP


def test_a_request_names_the_app_and_asks_for_json(settings):
    seen = []
    assert serving({"ok": True}, seen).get_json("https://api.example.test/jobs", {"a": "1"}) == {
        "ok": True
    }
    assert seen[0].headers["User-Agent"] == settings.HTTP_USER_AGENT
    assert str(seen[0].url) == "https://api.example.test/jobs?a=1"


def test_a_failing_server_is_tried_three_times_and_a_refusal_once():
    calls: list[int] = []
    sleeps: list[float] = []

    def failing(_request):
        calls.append(1)
        return httpx2.Response(503)

    with pytest.raises(SourceHttpError) as failure:
        client(failing, sleeps).get_json("https://api.example.test/jobs")
    assert failure.value.reason == "http_503"
    assert len(calls) == 3
    assert sleeps == [1.0, 2.0], "a little later each time"

    for status in (429, 403):
        calls.clear()

        def refusing(_request, status=status):
            calls.append(1)
            return httpx2.Response(status)

        with pytest.raises(RateLimited) as refusal:
            client(refusing).get_json("https://api.example.test/jobs")
        # Asking again a second after being told to slow down is how throttling becomes a ban.
        assert len(calls) == 1
        assert refusal.value.reason == f"http_{status}"


def test_other_answers_fail_once_with_a_reason():
    for response, reason in (
        (httpx2.Response(404), "http_404"),
        # A documented API that starts redirecting has changed; following would hide that.
        (httpx2.Response(302, headers={"Location": "https://elsewhere.example"}), "http_302"),
        (httpx2.Response(200, text="<html>maintenance</html>"), "not_json"),
    ):
        seen: list = []

        def handler(request, response=response, seen=seen):
            seen.append(request)
            return response

        with pytest.raises(SourceHttpError) as failure:
            client(handler).get_json("https://api.example.test/jobs")
        assert (failure.value.reason, len(seen)) == (reason, 1)


def test_a_network_failure_is_retried_and_a_timeout_is_not_a_refusal():
    def unreachable(_request):
        raise httpx2.ConnectError("refused")

    def hanging(_request):
        raise httpx2.ReadTimeout("slow")

    with pytest.raises(SourceHttpError) as down:
        client(unreachable).get_json("https://api.example.test/jobs")
    assert down.value.reason == "ConnectError"
    with pytest.raises(SourceHttpError) as slow:
        client(hanging).get_json("https://api.example.test/jobs")
    assert slow.value.reason == "timeout"
    assert not isinstance(slow.value, RateLimited)


def test_an_error_never_carries_the_query_string():
    url = "https://user:secret@api.example.test:8443/v1/search?app_id=abc&app_key=topsecret"
    assert redacted(url) == "https://api.example.test:8443/v1/search"
    with pytest.raises(SourceHttpError) as failure:
        client(lambda _request: httpx2.Response(404)).get_json(url)
    assert "topsecret" not in str(failure.value)
    assert "secret" not in str(failure.value)


# --- The connectors, against synthetic boards


def test_greenhouse_board():
    seen = []
    reading = Greenhouse().read_board("examplecorp", serving(fixture("greenhouse"), seen))
    assert str(seen[0].url) == (
        "https://boards-api.greenhouse.io/v1/boards/examplecorp/jobs?content=true"
    )
    analyst, analyste, manager = reading.postings
    assert analyst.source_id == "4011001"
    assert analyst.title == "Senior Data Analyst"
    assert analyst.url == "https://boards.greenhouse.io/examplecorp/jobs/4011001"
    assert analyst.location_text == "Toronto, ON (Hybrid)"
    assert analyst.locations == ["Toronto, ON (Hybrid)", "Toronto, Ontario, Canada"]
    assert analyst.workplace_type == "hybrid"
    assert analyst.language == "en"
    assert analyst.source_updated_at == datetime(2026, 11, 18, 19, 2, 11, tzinfo=UTC)
    # Entity-escaped on the wire: decoded, then stripped, with the script's content left out.
    assert analyst.description_text == (
        "Example Corp is hiring a Senior Data Analyst.\n\n5+ years of SQL\n\n"
        "Experience with R&D reporting\n\nThe salary range is $95,000 - $115,000 CAD."
    )
    # The list call carries no pay range; nothing is read into the salary from the text here.
    assert not analyst.has_salary
    assert (analyste.language, analyste.workplace_type) == ("fr", "remote")
    # Nothing says where the work is done, and that is not taken to mean on site.
    assert manager.workplace_type == "unknown"
    assert manager.locations == ["Vancouver, BC", "Vancouver"]
    assert [(entry.source_id, entry.reason) for entry in reading.unparsable] == [
        ("4011004", "no title"),
        ("", "no id"),
    ]


def test_the_location_words_are_taken_at_their_word_only():
    assert workplace_from_location("Remote - Canada") == "remote"
    assert workplace_from_location("Toronto (Hybrid / Remote)") == "hybrid"
    assert workplace_from_location("Toronto, ON") == "unknown"
    assert workplace_from_location("Premote Valley") == "unknown"


def test_lever_board():
    seen = []
    reading = Lever().read_board("exampleretail", serving(fixture("lever"), seen))
    assert str(seen[0].url) == "https://api.lever.co/v0/postings/exampleretail?mode=json"
    specialist, associate, analyst = reading.postings
    assert specialist.source_id == "a1b2c3d4-0000-4000-8000-000000000001"
    assert specialist.title == "Product Operations Specialist"
    assert specialist.url.endswith("/exampleretail/a1b2c3d4-0000-4000-8000-000000000001")
    assert specialist.apply_url.endswith("/apply")
    assert specialist.locations == ["Toronto", "Montreal"]
    assert (specialist.country, specialist.workplace_type) == ("CA", "hybrid")
    assert specialist.employment_type == "full_time"
    assert (specialist.salary_min, specialist.salary_max) == (Decimal("70000"), Decimal("85000"))
    assert (specialist.salary_currency, specialist.salary_period) == ("CAD", "year")
    assert specialist.published_at == datetime(2024, 11, 18, 15, 0, tzinfo=UTC)
    # The description, each extra list under its heading, the closing part, the salary note.
    assert specialist.description_text == (
        "Example Retail Ltd is looking for a product operations specialist.\n\n"
        "You will run the weekly planning process.\n\n"
        "What you bring\n3 years in operations\n\nComfort with SQL & spreadsheets\n\n"
        "We are an equal opportunity employer.\n\nBase salary; bonus eligible."
    )
    # A range sent upside down is put in order; a commitment in the company's own words that
    # is not one of the common ones stays unknown.
    assert (associate.salary_min, associate.salary_max) == (Decimal("21"), Decimal("24"))
    assert (associate.salary_currency, associate.salary_period) == ("CAD", "hour")
    assert (associate.workplace_type, associate.employment_type) == ("onsite", "unknown")
    assert (analyst.workplace_type, analyst.location_text, analyst.country) == ("unknown", "", "")
    assert not analyst.has_salary
    assert [entry.reason for entry in reading.unparsable] == ["no id"]


def test_ashby_board():
    seen = []
    reading = Ashby().read_board("examplelabs", serving(fixture("ashby"), seen))
    assert str(seen[0].url) == (
        "https://api.ashbyhq.com/posting-api/job-board/examplelabs?includeCompensation=true"
    )
    engineer, data = reading.postings
    assert engineer.source_id == "0f0e0d0c-0000-4000-8000-000000000001"
    assert engineer.title == "Machine Learning Engineer"
    assert engineer.locations == ["Toronto", "Waterloo"]
    assert (engineer.city, engineer.region, engineer.country) == ("Toronto", "Ontario", "Canada")
    assert (engineer.workplace_type, engineer.employment_type) == ("hybrid", "full_time")
    assert engineer.description_text == "Example Labs builds forecasting tools.\n\nPython\nPyTorch"
    assert engineer.published_at == datetime(2026, 11, 10, 16, 21, 55, 393000, tzinfo=UTC)
    # The salary component, not the equity range listed before it.
    assert (engineer.salary_min, engineer.salary_max) == (Decimal("140000"), Decimal("170000"))
    assert (engineer.salary_currency, engineer.salary_period) == ("CAD", "year")
    # No id in the entry: it is the last part of the posting's own address. No plain text:
    # the HTML is read. Equity alone is not a salary.
    assert data.source_id == "0f0e0d0c-0000-4000-8000-000000000002"
    assert data.description_text == "Build the pipelines.\n\nSQL\n\nAirflow"
    assert (data.workplace_type, data.employment_type) == ("remote", "contract")
    assert (data.city, data.country) == ("", "Canada")
    assert not data.has_salary
    # What the company chose not to list is not collected, and is counted as such.
    assert [(entry.source_id[-1:], entry.reason) for entry in reading.unparsable] == [
        ("3", "not listed"),
        ("", "no id"),
    ]


@pytest.mark.parametrize(
    ("source", "payload"),
    [
        (Greenhouse(), {"error": "not found"}),
        (Greenhouse(), {"jobs": "soon"}),
        (Lever(), {"ok": False}),
        (Ashby(), ["a", "list"]),
        (Ashby(), {"apiVersion": "2"}),
    ],
)
def test_an_answer_in_another_shape_is_a_changed_format(source, payload):
    with pytest.raises(FormatChanged):
        source.read_board("anything", serving(payload))


def test_the_sources_and_the_companies_agree_on_their_names():
    # Three lists in three files: what a company may be on, what a posting may come from,
    # and what there is a connector for.
    assert set(BOARD_SOURCES) == set(AtsType.values) - {AtsType.NONE}
    assert set(BOARD_SOURCES) <= set(Source.values)
    for name, source in BOARD_SOURCES.items():
        assert source.name == name
        # The plan's floor: no source is asked more often than every two seconds, and every
        # board has an interval that somebody decided.
        assert source.min_interval >= timedelta(seconds=2)
        assert source.refresh_every >= timedelta(hours=1)


# --- The breaker


def breaker(**overrides) -> Breaker:
    return Breaker(
        "greenhouse",
        **{"min_interval": timedelta(seconds=2), "jitter": timedelta(seconds=3), **overrides},
    )


def test_requests_to_one_source_are_spaced_whoever_makes_them(waits):
    # Two breakers, as two worker processes would have: the gap is in the database.
    assert breaker(rng=lambda: 0.0).run(lambda: "first") == "first"
    assert waits == []
    assert breaker(rng=lambda: 1.0).run(lambda: "second") == "second"
    assert len(waits) == 1
    assert 1.5 < waits[0] <= 2.0, "the floor, since the first request added no extra"
    breaker(rng=lambda: 0.0).run(lambda: "third")
    # The second request claimed the floor plus the whole random extra.
    assert 6.0 < waits[1] <= 7.0


def test_a_refusal_pauses_the_source_at_once_and_for_everyone(waits):
    calls: list[int] = []

    def refused():
        calls.append(1)
        raise RateLimited(429, "https://api.example.test/jobs?key=x")

    with pytest.raises(SourcePaused) as paused:
        breaker().run(refused)
    assert paused.value.reason == "http_429"
    state = SourceState.objects.get(source="greenhouse")
    assert state.pause_reason == "http_429"
    assert state.paused_until - state.paused_at == REFUSED_COOLDOWN

    # A new breaker, as after a deploy: it does not ask.
    with pytest.raises(SourcePaused):
        breaker().run(refused)
    assert len(calls) == 1

    # Once the pause has run out, the source is asked again and starts with a clean count.
    SourceState.objects.update(
        paused_until=timezone.now() - timedelta(seconds=1), next_request_at=None
    )
    assert breaker().run(lambda: "back") == "back"
    state.refresh_from_db()
    assert (state.paused_until, state.pause_reason, state.consecutive_failures) == (None, "", 0)


def test_three_failures_in_a_row_pause_it_and_a_success_in_between_does_not(waits):
    def failing():
        raise SourceHttpError("http_500", "https://api.example.test/jobs")

    for _ in range(2):
        with pytest.raises(SourceHttpError):
            breaker().run(failing)
    # A success clears the count.
    breaker().run(lambda: "fine")
    for _ in range(2):
        with pytest.raises(SourceHttpError):
            breaker().run(failing)
    assert SourceState.objects.get().paused_until is None
    with pytest.raises(SourcePaused) as paused:
        breaker().run(failing)
    assert paused.value.reason == "failures"
    state = SourceState.objects.get()
    assert state.paused_until - state.paused_at == FAILING_COOLDOWN


def test_a_long_queue_is_not_waited_for(waits):
    SourceState.objects.create(
        source="greenhouse", next_request_at=timezone.now() + MAX_WAIT + timedelta(seconds=30)
    )
    with pytest.raises(SourcePaused) as busy:
        breaker().run(lambda: "never")
    assert busy.value.reason == "busy"
    # Busy is not a pause: nothing to alert about, nothing to cool down from.
    assert SourceState.objects.get().paused_until is None
    assert waits == []


# --- What a reading does to the catalog


@pytest.fixture
def company():
    return Company.objects.create(
        name="Example Corp", ats_type="greenhouse", ats_slug="examplecorp"
    )


def _read(company, payload=None, now=None):
    reading = Greenhouse().read_board("examplecorp", serving(payload or fixture("greenhouse")))
    return store_reading(company, "greenhouse", reading, now or timezone.now())


def test_reading_a_board_twice_changes_nothing(company):
    first = _read(company)
    assert first == {"fetched": 3, "new": 3, "changed": 0, "reopened": 0, "closed": 0}
    again = _read(company)
    assert again == {"fetched": 3, "new": 0, "changed": 0, "reopened": 0, "closed": 0}
    assert JobPosting.objects.count() == 3
    posting = JobPosting.objects.get(source_id="4011001")
    assert posting.company == company
    assert posting.company_name == "Example Corp"
    assert posting.workplace_type == "hybrid"
    assert len(posting.content_hash) == 64
    assert posting.raw["requisition_id"] == "R-101"
    assert posting.last_seen_at > posting.first_seen_at


def test_a_changed_description_is_noticed(company):
    _read(company)
    payload = fixture("greenhouse")
    payload["jobs"][0]["content"] = "&lt;p&gt;Rewritten.&lt;/p&gt;"
    assert _read(company, payload)["changed"] == 1
    assert JobPosting.objects.get(source_id="4011001").description_text == "Rewritten."


def test_a_posting_is_closed_only_after_consecutive_readings_without_it(company):
    _read(company)
    payload = fixture("greenhouse")
    del payload["jobs"][0]

    assert CLOSE_AFTER_MISSED == 2
    assert _read(company, payload)["closed"] == 0
    missing = JobPosting.objects.get(source_id="4011001")
    assert (missing.missed_runs, missing.closed_at) == (1, None)

    # It comes back: one reading that missed it was the source's mistake.
    assert _read(company)["reopened"] == 0
    assert JobPosting.objects.get(source_id="4011001").missed_runs == 0

    _read(company, payload)
    assert _read(company, payload)["closed"] == 1
    closed = JobPosting.objects.get(source_id="4011001")
    assert closed.closed_at is not None
    # Closed, not deleted; and a third reading without it does not close it again.
    assert _read(company, payload)["closed"] == 0
    assert JobPosting.objects.count() == 3

    # Listed again later, it is the same row, open.
    assert _read(company)["reopened"] == 1
    reopened = JobPosting.objects.get(source_id="4011001")
    assert (reopened.closed_at, reopened.missed_runs) == (None, 0)
    assert reopened.first_seen_at == closed.first_seen_at


def test_a_structured_salary_wins_and_a_text_one_is_left_alone():
    company = Company.objects.create(name="Example Labs", ats_type="ashby", ats_slug="examplelabs")

    def read(payload):
        reading = Ashby().read_board("examplelabs", serving(payload))
        store_reading(company, "ashby", reading, timezone.now())

    read(fixture("ashby"))
    engineer = JobPosting.objects.get(title="Machine Learning Engineer")
    assert (engineer.salary_min, engineer.salary_origin) == (Decimal("140000.00"), "structured")
    data = JobPosting.objects.get(title="Data Engineer")
    assert data.salary_origin == "none"

    # A range read from the text by a later stage survives a reading that states none.
    JobPosting.objects.filter(pk=data.pk).update(salary_min=90000, salary_origin="text")
    payload = fixture("ashby")
    payload["jobs"][0]["compensation"] = {"summaryComponents": []}
    read(payload)
    data.refresh_from_db()
    assert (data.salary_min, data.salary_origin) == (Decimal("90000.00"), "text")
    # The source used to state a range and no longer does: it is not kept as if it still did.
    engineer.refresh_from_db()
    assert (engineer.salary_min, engineer.salary_max, engineer.salary_origin) == (
        None,
        None,
        "none",
    )


# --- Reading the boards that are due


def boards(routes: dict[str, httpx2.Response | dict | list], seen: list | None = None):
    """A client that answers by host: a payload, or a whole response."""

    def handler(request):
        if seen is not None:
            seen.append(str(request.url))
        answer = routes[request.url.host]
        return answer if isinstance(answer, httpx2.Response) else httpx2.Response(200, json=answer)

    return client(handler)


GREENHOUSE, LEVER, ASHBY = "boards-api.greenhouse.io", "api.lever.co", "api.ashbyhq.com"


def test_due_boards_are_read_recorded_and_rescheduled(company):
    lever = Company.objects.create(
        name="Example Retail Ltd", ats_type="lever", ats_slug="exampleretail"
    )
    later = Company.objects.create(
        name="Not Due Inc", ats_type="ashby", ats_slug="notdue",
        next_poll_at=timezone.now() + timedelta(hours=1),
    )  # fmt: skip
    Company.objects.create(name="Asleep Inc", ats_type="ashby", ats_slug="asleep", active=False)
    Company.objects.create(name="No Board Inc")

    seen: list[str] = []
    http = boards({GREENHOUSE: fixture("greenhouse"), LEVER: fixture("lever")}, seen)
    before = timezone.now()
    counts = polling.poll_due(http)
    assert counts == {"boards": 2, "ok": 2, "failed": 0, "paused": 0, "new": 6, "closed": 0}
    assert len(seen) == 2

    run = SourceRun.objects.get(company=company)
    assert (run.kind, run.outcome, run.board) == (RunKind.POLL, RunOutcome.OK, "examplecorp")
    assert run.counts == {
        "fetched": 3, "unparsable": 2, "new": 3, "changed": 0, "reopened": 0, "closed": 0,
        "linked": 0,
    }  # fmt: skip
    # Nothing a source returned is dropped in silence.
    assert run.unparsable == [
        {
            "source_id": "4011004",
            "url": "https://boards.greenhouse.io/examplecorp/jobs/4011004",
            "reason": "no title",
        },
        {"source_id": "", "url": "", "reason": "no id"},
    ]  # fmt: skip

    for polled in (company, lever):
        polled.refresh_from_db()
        wait = polled.next_poll_at - before
        assert timedelta(hours=6) <= wait <= timedelta(hours=6, minutes=31)
    later.refresh_from_db()
    assert JobPosting.objects.filter(company=later).count() == 0
    # Nothing is due now, so a second run asks nobody.
    assert polling.poll_due(http)["boards"] == 0
    assert len(seen) == 2


def test_a_board_being_read_is_not_due_for_a_second_run(company):
    now = timezone.now()
    assert polling.claim_due(now) == [company]
    assert polling.claim_due(now) == []


def test_a_refusal_stops_that_source_and_the_owner_hears_once(company, make_user):
    owner, member = make_user(role=Role.OWNER), make_user()
    second = Company.objects.create(name="Second Corp", ats_type="greenhouse", ats_slug="second")
    lever = Company.objects.create(
        name="Example Retail Ltd", ats_type="lever", ats_slug="exampleretail"
    )

    seen: list[str] = []
    http = boards({GREENHOUSE: httpx2.Response(429), LEVER: fixture("lever")}, seen)
    counts = polling.poll_due(http)
    assert counts["paused"] == 1
    assert counts["ok"] == 1, "the other source goes on"
    # One request reached the source that refused; its second board was not asked.
    assert sum(GREENHOUSE in url for url in seen) == 1

    run = SourceRun.objects.get(company=company)
    assert (run.outcome, run.error) == (RunOutcome.PAUSED, "http_429")
    assert not SourceRun.objects.filter(company=second).exists()
    state = SourceState.objects.get(source="greenhouse")
    for held in (company, second):
        held.refresh_from_db()
        assert held.next_poll_at == state.paused_until, "due again when the pause ends"
    lever.refresh_from_db()
    assert lever.next_poll_at > timezone.now() + timedelta(hours=5)

    # While it is paused its boards are left alone, not tried and refused every run.
    assert polling.poll_due(http)["boards"] == 0

    assert polling.alert_paused() == 1
    assert polling.alert_paused() == 0, "once per pause, not once per run"
    with tenant_context(owner.pk):
        alert = Notification.objects.get()
        assert alert.title == "Greenhouse is paused"
        assert "429" in alert.body
    with tenant_context(member.pk):
        assert not Notification.objects.exists()


@pytest.mark.parametrize(
    ("answer", "outcome", "error"),
    [
        ({"unexpected": True}, RunOutcome.CHANGED, "no jobs list"),
        (httpx2.Response(404), RunOutcome.ERROR, "http_404"),
    ],
)
def test_a_reading_that_failed_says_nothing_about_any_posting(company, answer, outcome, error):
    polling.poll_due(boards({GREENHOUSE: fixture("greenhouse")}))
    Company.objects.update(next_poll_at=None)

    counts = polling.poll_due(boards({GREENHOUSE: answer}))
    assert (counts["failed"], counts["ok"]) == (1, 0)
    run = SourceRun.objects.order_by("-id").first()
    assert (run.outcome, run.error) == (outcome, error)
    # No absence is counted, and the board is not asked again any sooner for having failed.
    assert not JobPosting.objects.exclude(missed_runs=0).exists()
    company.refresh_from_db()
    assert company.next_poll_at > timezone.now() + timedelta(hours=5)


# --- The probe


def test_the_probe_reports_and_records_without_touching_the_catalog(monkeypatch):
    http = boards({ASHBY: fixture("ashby")})
    monkeypatch.setattr("apps.sources.management.commands.probe.PoliteClient", lambda: http)
    out = io.StringIO()
    call_command("probe", "ashby", "examplelabs", stdout=out)
    printed = out.getvalue()
    assert "2 posting(s), 2 not understood" in printed
    assert "not understood, not listed: 1" in printed
    assert "with a structured salary: 1" in printed
    assert "workplace: hybrid 1, remote 1" in printed
    assert "OK" in printed
    # Counts only: a posting's own words never reach the terminal.
    assert "forecasting" not in printed

    run = SourceRun.objects.get()
    assert (run.kind, run.outcome, run.board) == (RunKind.PROBE, RunOutcome.OK, "examplelabs")
    assert run.counts == {"fetched": 2, "unparsable": 2}
    assert not JobPosting.objects.exists()
    assert not Company.objects.exists()


def test_the_probe_fails_loudly_on_a_board_it_cannot_read(monkeypatch):
    def probing(answer):
        http = boards({LEVER: answer})
        monkeypatch.setattr("apps.sources.management.commands.probe.PoliteClient", lambda: http)
        call_command("probe", "lever", "exampleretail", stdout=io.StringIO())

    with pytest.raises(CommandError, match="CHANGED: not a list of postings"):
        probing({"ok": False})
    with pytest.raises(CommandError, match="ERROR: http_404"):
        probing(httpx2.Response(404))
    # Every entry answered, none understood: the format changed without any request failing.
    with pytest.raises(CommandError, match="CHANGED: no entry could be read"):
        probing([{"text": "no id"}, {"text": "no id either"}])
    assert SourceRun.objects.order_by("-id").first().outcome == RunOutcome.CHANGED
    with pytest.raises(CommandError, match="PAUSED: http_429"):
        probing(httpx2.Response(429))
    with pytest.raises(CommandError):
        call_command("probe", "indeed", "anything", stdout=io.StringIO())


# --- Upkeep


def test_old_readings_are_cleared_with_the_housekeeping():
    now = timezone.now()
    old = SourceRun.objects.create(
        source="lever", started_at=now - SOURCE_RUN_RETENTION - timedelta(days=1)
    )
    recent = SourceRun.objects.create(source="lever", started_at=now - timedelta(days=1))
    housekeeping()
    assert not SourceRun.objects.filter(pk=old.pk).exists()
    assert SourceRun.objects.filter(pk=recent.pk).exists()


def test_the_owner_sees_how_each_source_is_doing(company, make_user, client_for):
    polling.poll_due(boards({GREENHOUSE: httpx2.Response(403)}))
    Company.objects.create(name="Example Retail Ltd", ats_type="lever", ats_slug="exampleretail")
    polling.poll_due(boards({LEVER: fixture("lever")}))

    sources = client_for(make_user(role=Role.OWNER)).get("/api/operations").json()["sources"]
    greenhouse, lever = sources
    assert (greenhouse["source"], greenhouse["paused"]) == ("greenhouse", True)
    assert greenhouse["pause_reason"] == "http_403"
    assert greenhouse["paused_until"] is not None
    assert (greenhouse["last_outcome"], greenhouse["last_error"]) == ("paused", "http_403")
    assert (greenhouse["runs_last_day"], greenhouse["failures_last_day"]) == (1, 1)
    assert greenhouse["last_success_at"] is None
    assert (lever["source"], lever["paused"], lever["last_outcome"]) == ("lever", False, "ok")
    assert lever["failures_last_day"] == 0
    assert lever["last_success_at"] is not None
