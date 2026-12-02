"""Finding the board of an employer a saved search named, and following it for the person."""

from __future__ import annotations

import json
from pathlib import Path

import httpx2
import pytest
from django.utils import timezone

from apps.accounts.models import Role
from apps.companies.models import Company
from apps.postings.models import JobPosting
from apps.profiles.models import SavedSearch, SearchMatch, Unfollowed, Watch
from apps.ranking.models import HiddenCompany
from apps.sources import breaker as breaker_module
from apps.sources import discovery
from apps.sources.http import PoliteClient
from apps.sources.linking import company_named
from apps.sources.models import EmployerProbe, RunKind, SourceRun, SourceState
from apps.tenancy.context import tenant_context

pytestmark = pytest.mark.django_db

LEVER_BOARD = json.loads(
    (Path(__file__).parent / "fixtures" / "sources" / "lever_board.json").read_text()
)


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr(breaker_module, "wait_for", lambda _seconds: None)


def lever_board(*titles):
    return [{**LEVER_BOARD[0], "id": f"job-{n}", "text": title} for n, title in enumerate(titles)]


def boards(served: dict[str, object], seen: list[str]) -> PoliteClient:
    """Answers each board address in ``served``; anything else is not there (404)."""

    def handler(request):
        seen.append(f"{request.url.host}{request.url.path}")
        for path, payload in served.items():
            if request.url.path.endswith(path):
                if isinstance(payload, int):
                    return httpx2.Response(payload)
                return httpx2.Response(200, json=payload)
        return httpx2.Response(404, json={"error": "not found"})

    return PoliteClient(transport=httpx2.MockTransport(handler), sleep=lambda _seconds: None)


def found_by_search(user, employer="Ledger Labs Inc.", title="Data Analyst", number=1):
    """An aggregator's result for this employer, which one of the person's searches returned."""
    now = timezone.now()
    posting = JobPosting.objects.create(
        source="adzuna",
        source_id=f"adz-{employer}-{number}",
        company_name=employer,
        title=title,
        description_text="The first lines of a job.",
        description_is_snippet=True,
        first_seen_at=now,
        last_seen_at=now,
    )
    with tenant_context(user.pk):
        search, _ = SavedSearch.objects.get_or_create(name="data", what="data analyst")
        SearchMatch.objects.create(
            saved_search=search, posting=posting, query="data analyst",
            first_matched_at=now, last_matched_at=now,
        )  # fmt: skip
    return posting


def watches_of(user):
    with tenant_context(user.pk):
        return list(Watch.objects.values_list("company__name", "origin"))


def test_a_board_with_a_job_the_search_found_is_followed_for_the_person(make_user):
    person, bystander = make_user(), make_user()
    result = found_by_search(person)
    seen: list[str] = []
    http = boards(
        {"/v0/postings/ledgerlabs": lever_board("Senior Data Analyst", "Data Analyst")}, seen
    )

    counts = discovery.discover(http)
    assert counts == {"employers": 1, "probed": 1, "found": 1, "followed": 1}
    # One public read per system, in turn, until a board with that job on it answered.
    assert seen == [
        "boards-api.greenhouse.io/v1/boards/ledgerlabs/jobs",
        "api.lever.co/v0/postings/ledgerlabs",
    ]
    company = Company.objects.get(ats_type="lever", ats_slug="ledgerlabs")
    assert company.name == "Ledger Labs Inc."
    result.refresh_from_db()
    assert result.company == company
    assert watches_of(person) == [("Ledger Labs Inc.", "auto")]
    assert watches_of(bystander) == []
    probe = EmployerProbe.objects.get()
    assert (probe.name_key, probe.outcome, probe.company) == ("ledger labs", "found", company)
    runs = SourceRun.objects.filter(kind=RunKind.PROBE).order_by("id")
    assert [(run.source, run.board, run.error) for run in runs] == [
        ("greenhouse", "ledgerlabs", "no_board"),
        ("lever", "ledgerlabs", ""),
    ]
    # A later result under the same name reaches the same company.
    assert company_named("LEDGER LABS") == company

    # Looked for once: the next run asks nobody anything, and follows nothing twice.
    assert discovery.discover(boards({}, seen)) == {
        "employers": 0,
        "probed": 0,
        "found": 0,
        "followed": 0,
    }
    assert len(seen) == 2


def test_a_board_of_the_same_name_without_the_jobs_is_somebody_elses(make_user):
    person = make_user()
    found_by_search(person)
    seen: list[str] = []
    http = boards({"/v0/postings/ledgerlabs": lever_board("Barista", "Line Cook")}, seen)

    assert discovery.discover(http)["found"] == 0
    # Both names on all three systems: nothing confirmed it.
    assert len(seen) == 6
    assert "api.lever.co/v0/postings/ledger-labs" in seen
    assert EmployerProbe.objects.get().outcome == "unconfirmed"
    assert Company.objects.count() == 0
    assert watches_of(person) == []
    # Boards that are not there are answers, not failures: no source was paused for them.
    assert not SourceState.objects.filter(paused_until__isnull=False).exists()
    assert set(SourceState.objects.values_list("consecutive_failures", flat=True)) == {0}


def test_a_source_that_says_stop_leaves_the_employer_for_the_next_run(make_user):
    person = make_user()
    found_by_search(person)
    seen: list[str] = []
    http = boards({"/v1/boards/ledgerlabs/jobs": 429}, seen)

    counts = discovery.discover(http)
    assert (counts["probed"], counts["paused"]) == (0, 1)
    assert seen == ["boards-api.greenhouse.io/v1/boards/ledgerlabs/jobs"]
    assert not EmployerProbe.objects.exists(), "not known yet, so not recorded"
    assert SourceState.objects.get(source="greenhouse").paused_until is not None


def test_the_board_already_in_the_catalog_is_used_and_kept_under_its_own_name(make_user):
    person = make_user()
    known = Company.objects.create(name="LedgerLabs", ats_type="lever", ats_slug="ledgerlabs")
    found_by_search(person)
    http = boards({"/v0/postings/ledgerlabs": lever_board("Data Analyst")}, [])

    assert discovery.discover(http)["found"] == 1
    assert Company.objects.count() == 1
    known.refresh_from_db()
    assert known.name == "LedgerLabs"
    assert company_named("Ledger Labs Inc.") == known
    assert watches_of(person) == [("LedgerLabs", "auto")]


def test_nobody_is_followed_to_a_company_they_hid_let_go_of_or_already_follow(make_user):
    company = Company.objects.create(name="Ledger Labs", ats_type="lever", ats_slug="ledgerlabs")
    let_go, hid, follows, fresh = make_user(), make_user(), make_user(), make_user()
    guest = make_user(role=Role.DEMO)
    for number, person in enumerate([let_go, hid, follows, fresh, guest]):
        result = found_by_search(person, number=number)
        result.company = company
        result.save()
    with tenant_context(let_go.pk):
        Unfollowed.objects.create(company=company, name_key="ledger labs")
    with tenant_context(hid.pk):
        HiddenCompany.objects.create(name="Ledger Labs", name_key="ledger labs")
    with tenant_context(follows.pk):
        Watch.objects.create(company=company, note="mine")

    assert discovery.follow_found() == 1
    assert watches_of(fresh) == [("Ledger Labs", "auto")]
    assert watches_of(let_go) == watches_of(hid) == watches_of(guest) == []
    assert watches_of(follows) == [("Ledger Labs", "manual")]


def test_a_full_catalog_is_not_looked_for_boards_it_could_not_hold(make_user, monkeypatch):
    person = make_user()
    found_by_search(person)
    monkeypatch.setattr(discovery, "MAX_COMPANIES", 0)
    seen: list[str] = []
    counts = discovery.discover(boards({}, seen))
    assert (counts["catalog_full"], counts["probed"], seen) == (1, 0, [])


def test_slugs_follow_the_employers_own_name():
    assert discovery.slugs_for("Ledger Labs Inc.") == ["ledgerlabs", "ledger-labs"]
    assert discovery.slugs_for("Acme") == ["acme"]
    assert discovery.slugs_for("Café Société Ltd") == ["cafesociete", "cafe-societe"]
    assert discovery.slugs_for("!!!") == []
