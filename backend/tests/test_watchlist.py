"""Following companies, adding one from its board's address, and loading a catalog file."""

from __future__ import annotations

import io
import json

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.utils import timezone

from apps.accounts.models import Role
from apps.companies.models import Company, CompanyOffice
from apps.postings.models import JobPosting
from apps.profiles import watchlist
from apps.profiles.models import Unfollowed, Watch
from apps.sources.detect import BoardRef, board_from_url, board_page, is_refused_site
from apps.sources.models import SourceRun
from apps.tenancy.context import tenant_context

pytestmark = pytest.mark.django_db

JSON = "application/json"


@pytest.fixture
def member(make_user):
    return make_user()


@pytest.fixture
def client(member, client_for):
    return client_for(member)


def _post(client, path, body):
    return client.post(path, data=body, content_type=JSON)


# --- Recognising a board from its address


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://boards.greenhouse.io/examplecorp", BoardRef("greenhouse", "examplecorp")),
        (
            "https://job-boards.greenhouse.io/examplecorp/jobs/4011001?gh_src=abc",
            BoardRef("greenhouse", "examplecorp", "4011001"),
        ),
        (
            "https://boards.greenhouse.io/embed/job_board?for=examplecorp",
            BoardRef("greenhouse", "examplecorp"),
        ),
        ("https://jobs.lever.co/exampleretail/", BoardRef("lever", "exampleretail")),
        (
            "https://jobs.lever.co/exampleretail/a1b2c3d4-0000-4000-8000-000000000001/apply",
            BoardRef("lever", "exampleretail", "a1b2c3d4-0000-4000-8000-000000000001"),
        ),
        ("https://jobs.ashbyhq.com/Example-Labs", BoardRef("ashby", "Example-Labs")),
        (
            "https://jobs.ashbyhq.com/examplelabs/0f0e0d0c-0000-4000-8000-000000000001",
            BoardRef("ashby", "examplelabs", "0f0e0d0c-0000-4000-8000-000000000001"),
        ),
        # Not a board this app reads, or not an address at all: never guessed at.
        ("https://example.org/careers", None),
        ("https://boards.greenhouse.io/", None),
        ("https://jobs.eu.lever.co/exampleretail", None),
        ("https://jobs.lever.co/../../etc", None),
        ("https://boards.greenhouse.io/embed/job_board?for=a/b", None),
        ("ftp://jobs.lever.co/exampleretail", None),
        ("javascript:alert(1)", None),
        ("not an address", None),
    ],
)
def test_a_board_is_recognised_from_its_address_alone(url, expected):
    assert board_from_url(url) == expected


@pytest.mark.parametrize(
    ("ats_type", "slug", "expected"),
    [
        ("greenhouse", "examplecorp", "https://job-boards.greenhouse.io/examplecorp"),
        ("lever", "exampleretail", "https://jobs.lever.co/exampleretail"),
        ("ashby", "Example-Labs", "https://jobs.ashbyhq.com/Example-Labs"),
        # No board, or a name no board could have: no address rather than a built-up path.
        ("none", "", ""),
        ("lever", "", ""),
        ("lever", "../admin", ""),
        ("lever", "a/b?c", ""),
    ],
)
def test_a_boards_page_is_built_from_its_system_and_name(ats_type, slug, expected):
    assert board_page(ats_type, slug) == expected
    if expected:
        # The page given to a person is one the app would recognise as the same board.
        assert board_from_url(expected) == BoardRef(ats_type, slug)


def test_sites_that_must_be_pasted_are_known():
    assert is_refused_site("https://www.linkedin.com/jobs/view/123")
    assert is_refused_site("https://ca.indeed.com/viewjob?jk=abc")
    assert is_refused_site("https://indeed.ca/job/x")
    assert not is_refused_site("https://notlinkedin.com/jobs")
    assert not is_refused_site("https://boards.greenhouse.io/examplecorp")


# --- Following


def test_a_person_finds_follows_and_stops_following_a_company(client, member):
    corp = Company.objects.create(
        name="Example Corp", ats_type="greenhouse", ats_slug="examplecorp", tags=["fintech"]
    )
    Company.objects.create(name="Example Labs", ats_type="ashby", ats_slug="examplelabs")
    Company.objects.create(name="Example Asleep", active=False)

    assert client.get("/api/watchlist").json() == []
    found = client.get("/api/companies?q=example").json()
    assert [(c["name"], c["watched"]) for c in found] == [
        ("Example Corp", False),
        ("Example Labs", False),
    ]
    assert [c["name"] for c in client.get("/api/companies?q=LABS").json()] == ["Example Labs"]

    followed = _post(client, "/api/watchlist", {"company_id": corp.pk, "note": "Friend there"})
    assert followed.status_code == 201
    watch = followed.json()
    assert watch["company"] == {
        "id": corp.pk,
        "name": "Example Corp",
        "site": "",
        "board_url": "https://job-boards.greenhouse.io/examplecorp",
        "tags": ["fintech"],
        "ats_type": "greenhouse",
        "watched": True,
    }
    assert (watch["open_postings"], watch["last_read_at"], watch["last_read_outcome"]) == (
        0,
        None,
        None,
    )
    assert _post(client, "/api/watchlist", {"company_id": corp.pk}).status_code == 409
    assert _post(client, "/api/watchlist", {"company_id": 999_999}).status_code == 422
    assert client.get("/api/companies?q=corp").json()[0]["watched"] is True

    url = f"/api/watchlist/{watch['id']}"
    noted = client.patch(url, data={"note": "Applied in 2025"}, content_type=JSON).json()
    assert noted["note"] == "Applied in 2025"
    assert client.delete(url).status_code == 204
    assert client.get("/api/watchlist").json() == []
    assert Company.objects.filter(pk=corp.pk).exists(), "the company stays in the catalog"
    # Kept, so that a saved search that finds it again does not follow it again.
    with tenant_context(member.pk):
        assert list(Unfollowed.objects.values_list("company_id", flat=True)) == [corp.pk]


def test_a_watch_carries_its_origin_focus_and_the_persons_own_tags(client, member):
    corp = Company.objects.create(name="Example Corp", ats_type="lever", ats_slug="examplecorp")
    watch = _post(client, "/api/watchlist", {"company_id": corp.pk}).json()
    assert (watch["origin"], watch["focus"], watch["tags"], watch["suggested_tags"]) == (
        "manual",
        "normal",
        [],
        [],
    )
    url = f"/api/watchlist/{watch['id']}"
    with tenant_context(member.pk):
        Watch.objects.filter(pk=watch["id"]).update(
            suggested_tags=["fintech", "payments"], suggested_quote="cards for small shops"
        )
    # Saving tags settles the suggestion, whether it was taken, changed or put aside.
    saved = client.patch(url, data={"tags": [" Fintech ", "lending"]}, content_type=JSON).json()
    assert (saved["tags"], saved["suggested_tags"], saved["suggested_quote"]) == (
        ["fintech", "lending"],
        [],
        "",
    )
    # A note alone leaves the rest as it was.
    noted = client.patch(url, data={"note": "met them"}, content_type=JSON).json()
    assert (noted["note"], noted["tags"], noted["focus"]) == (
        "met them",
        ["fintech", "lending"],
        "normal",
    )
    for bad in (
        {"focus": "obsessed"},
        {"tags": ["<b>"]},
        {"tags": ["x" * 31]},
        {"tags": ["a", "b", "c", "d", "e", "f"]},
    ):
        assert client.patch(url, data=bad, content_type=JSON).status_code == 422


def test_a_watch_says_how_its_board_is_doing(client):
    company = Company.objects.create(name="Example Corp", ats_type="lever", ats_slug="examplecorp")
    now = timezone.now()
    for number, closed in enumerate([None, None, now]):
        JobPosting.objects.create(
            source="lever", source_id=str(number), company=company, title="A job",
            first_seen_at=now, last_seen_at=now, closed_at=closed,
        )  # fmt: skip
    SourceRun.objects.create(source="lever", company=company, started_at=now, outcome="error")
    _post(client, "/api/watchlist", {"company_id": company.pk})
    watch = client.get("/api/watchlist").json()[0]
    assert (watch["open_postings"], watch["last_read_outcome"]) == (2, "error")
    assert watch["last_read_at"] is not None


def test_a_copy_a_search_found_is_not_counted_as_the_boards(client):
    # A search result whose employer is in the catalog is attached to that company. The number
    # on a watch stands beside when the board was read, so it counts the board's own postings:
    # the same job found twice would otherwise be two.
    company = Company.objects.create(name="Example Corp", ats_type="lever", ats_slug="examplecorp")
    now = timezone.now()
    for source, source_id in [("lever", "1"), ("lever", "2"), ("adzuna", "1"), ("adzuna", "9")]:
        JobPosting.objects.create(
            source=source, source_id=source_id, company=company, title="A job",
            first_seen_at=now, last_seen_at=now,
        )  # fmt: skip
    _post(client, "/api/watchlist", {"company_id": company.pk})

    assert client.get("/api/watchlist").json()[0]["open_postings"] == 2


def test_a_company_is_added_from_its_boards_address(client, make_user, client_for):
    added = _post(
        client,
        "/api/companies",
        {"url": "https://jobs.lever.co/exampleretail/a1b2c3d4-0000-4000-8000-000000000001"},
    )
    assert added.status_code == 201
    company = Company.objects.get()
    assert (company.ats_type, company.ats_slug, company.name) == (
        "lever",
        "exampleretail",
        "exampleretail",
    )
    assert company.next_poll_at is None, "due at the next run, which also checks it exists"
    assert added.json()["company"]["watched"] is True

    # Somebody else giving the same board follows the same row; nothing is added twice.
    other = client_for(make_user())
    again = _post(
        other,
        "/api/companies",
        {"url": "https://jobs.lever.co/ExampleRetail", "name": "Example Retail Ltd", "note": "x"},
    )
    assert again.status_code == 201
    assert Company.objects.count() == 1
    assert again.json()["company"]["id"] == company.pk
    assert Company.objects.get().name == "exampleretail", "an existing name is not overwritten"
    # And giving it again oneself changes nothing.
    assert (
        _post(client, "/api/companies", {"url": "https://jobs.lever.co/exampleretail"}).status_code
        == 201
    )
    assert len(client.get("/api/watchlist").json()) == 1


def test_an_address_that_cannot_be_read_is_refused_with_what_to_do(client, monkeypatch):
    linkedin = _post(client, "/api/companies", {"url": "https://www.linkedin.com/company/x/jobs"})
    assert linkedin.status_code == 422
    assert "company's own job board" in linkedin.json()["detail"]
    careers = _post(client, "/api/companies", {"url": "https://example.org/careers"})
    assert careers.status_code == 422
    assert "Greenhouse, Lever and Ashby" in careers.json()["detail"]
    assert _post(client, "/api/companies", {"url": "javascript:alert(1)"}).status_code == 422
    assert not Company.objects.exists()

    monkeypatch.setattr(watchlist, "MAX_COMPANIES", 0)
    full = _post(client, "/api/companies", {"url": "https://jobs.ashbyhq.com/examplelabs"})
    assert full.status_code == 409


def test_what_someone_follows_is_theirs_and_the_guest_sees_no_catalog(
    client, member, make_user, client_for
):
    company = Company.objects.create(name="Example Corp")
    other_user = make_user()
    other = client_for(other_user)
    theirs = _post(other, "/api/watchlist", {"company_id": company.pk, "note": "private"}).json()

    assert client.get("/api/watchlist").json() == []
    assert client.get("/api/companies").json()[0]["watched"] is False
    url = f"/api/watchlist/{theirs['id']}"
    assert client.patch(url, data={"note": "x"}, content_type=JSON).status_code == 404
    assert client.delete(url).status_code == 404
    # Each follows the same shared company with a row of their own.
    assert _post(client, "/api/watchlist", {"company_id": company.pk}).status_code == 201
    with tenant_context(member.pk):
        assert Watch.objects.count() == 1

    guest = client_for(make_user(role=Role.DEMO))
    assert guest.get("/api/watchlist").json() == []
    assert guest.get("/api/companies").status_code == 403
    assert _post(guest, "/api/companies", {"url": "https://jobs.lever.co/x"}).status_code == 403
    assert _post(guest, "/api/watchlist", {"company_id": company.pk}).status_code == 403


# --- Loading a catalog file

CATALOG = {
    "companies": [
        {
            "name": "Example Corp",
            "site": "https://example.org",
            "ats_type": "greenhouse",
            "ats_slug": "examplecorp",
            "tags": ["fintech"],
            "email_domains": ["example.org"],
            "offices": [
                {
                    "label": "Toronto",
                    "address": "100 Example Street, Toronto, ON",
                    "city": "Toronto",
                    "region": "Ontario",
                    "country": "Canada",
                    "latitude": "43.648000",
                    "longitude": "-79.380000",
                    "geocode_source": "manual",
                    "verified_on": "2026-11-29",
                }
            ],
        },
        {"name": "Example Agency", "tags": ["ai"]},
    ]
}


def _load(tmp_path, data, *args):
    path = tmp_path / "catalog.json"
    path.write_text(json.dumps(data) if not isinstance(data, str) else data)
    out = io.StringIO()
    call_command("import_companies", str(path), *args, stdout=out)
    return out.getvalue()


def test_a_catalog_file_is_loaded_once_however_often_it_is_run(tmp_path):
    assert "Would have: 2 created" in _load(tmp_path, CATALOG, "--dry-run")
    assert not Company.objects.exists(), "a dry run writes nothing"

    assert "2 created, 0 updated, 0 unchanged, 1 offices added" in _load(tmp_path, CATALOG)
    corp = Company.objects.get(ats_slug="examplecorp")
    office = corp.offices.get()
    assert (corp.tags, corp.email_domains) == (["fintech"], ["example.org"])
    assert (str(office.latitude), office.geocode_source) == ("43.648000", "manual")
    assert Company.objects.get(name="Example Agency").ats_type == "none"

    assert "0 created, 0 updated, 2 unchanged, 0 offices added" in _load(tmp_path, CATALOG)

    # A correction in the file reaches the row it is about; an office is known by its address.
    changed = json.loads(json.dumps(CATALOG))
    changed["companies"][0]["tags"] = ["fintech", "payments"]
    changed["companies"][0]["offices"][0]["address"] = "100  example street,  Toronto, ON"
    changed["companies"][0]["offices"][0]["label"] = "Head office"
    changed["companies"][0]["offices"].append({"address": "200 Other Avenue, Waterloo, ON"})
    result = _load(tmp_path, changed)
    assert "0 created, 1 updated, 1 unchanged, 1 offices added, 1 offices updated" in result
    assert Company.objects.count() == 2
    assert CompanyOffice.objects.count() == 2
    assert corp.offices.get(label="Head office").address == "100  example street,  Toronto, ON"


@pytest.mark.parametrize(
    ("data", "message"),
    [
        ("not json", "not JSON"),
        ({"companies": [{"name": ""}]}, "companies.0.name"),
        ({"companies": [{"name": "X", "ats_type": "lever"}]}, "both its system and its name"),
        ({"companies": [{"name": "X", "ats_type": "lever", "ats_slug": "a/b"}]}, "characters"),
        ({"companies": [{"name": "X", "site": "javascript:alert(1)"}]}, "http or https"),
        ({"companies": [{"name": "X", "invented": 1}]}, "companies.0.invented"),
        (
            {
                "companies": [
                    {"name": "X", "offices": [{"address": "1 Some Street", "latitude": 1}]}
                ]
            },
            "both coordinates or neither",
        ),
    ],
)
def test_a_file_with_a_mistake_loads_nothing(tmp_path, data, message):
    Company.objects.create(name="Already here")
    with pytest.raises(CommandError, match=message):
        _load(tmp_path, data)
    assert Company.objects.count() == 1


def test_a_mistake_is_located_without_repeating_the_files_values(tmp_path):
    data = {"companies": [{"name": "Secretive Target Inc", "ats_type": "workday"}]}
    with pytest.raises(CommandError) as error:
        _load(tmp_path, data)
    assert "companies.0.ats_type" in str(error.value)
    assert "Secretive" not in str(error.value)
    with pytest.raises(CommandError, match="Could not read the file"):
        call_command("import_companies", str(tmp_path / "missing.json"), stdout=io.StringIO())
