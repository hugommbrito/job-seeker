"""The admin: for the owner, over shared tables only, and only on an internal host."""

from __future__ import annotations

import pytest
from django.apps import apps
from django.contrib.admin.models import LogEntry
from django.test import Client
from django.urls import URLPattern, URLResolver, get_resolver
from django.utils import timezone

from apps.accounts.demo import DemoAccess
from apps.accounts.models import LoginThrottle, Role, User
from apps.companies.models import Company
from apps.postings.models import JobPosting
from apps.sources.models import SourceState
from apps.tenancy.models import TenantModel
from config.admin import site
from tests.canaries import plant
from tests.conftest import PASSWORD

pytestmark = pytest.mark.django_db

HOST = "localhost:8001"


@pytest.fixture(autouse=True)
def internal_host(settings):
    settings.ADMIN_HOSTS = [HOST]


def on_admin(client: Client, path: str, **extra):
    return client.get(path, HTTP_HOST=HOST, **extra)


@pytest.fixture
def owner(make_user, client_for):
    return client_for(make_user(role=Role.OWNER))


def test_the_public_site_has_no_admin(settings, owner):
    # The same path on the public host is the web client's catch-all, never the admin.
    public = owner.get("/admin/")
    assert b"job-seeker: catalog" not in public.content
    assert "admin/login" not in public.headers.get("Location", "")
    # With no internal host configured, which is the default, it is served nowhere.
    settings.ADMIN_HOSTS = []
    assert b"job-seeker: catalog" not in on_admin(owner, "/admin/").content


def test_an_internal_host_gets_the_admin_and_not_the_app(owner):
    index = on_admin(owner, "/admin/")
    assert index.status_code == 200
    assert b"job-seeker: catalog and operations" in index.content
    assert on_admin(Client(), "/health").json() == {"status": "ok"}
    assert on_admin(owner, "/api/profile").status_code == 404
    assert on_admin(owner, "/").headers["Location"] == "/admin/"


def test_only_the_owner_gets_in(make_user, client_for):
    anonymous = on_admin(Client(), "/admin/")
    assert anonymous.status_code == 302
    assert anonymous.headers["Location"].startswith("/admin/login/")
    member = on_admin(client_for(make_user()), "/admin/")
    assert member.status_code == 302, "signed in, and still sent to the sign-in page"
    assert on_admin(client_for(make_user()), "/admin/companies/company/").status_code == 302
    guest = on_admin(client_for(make_user(role=Role.DEMO)), "/admin/")
    assert guest.status_code == 403
    assert guest.json() == {"detail": "Not available to the demo account."}


def test_signing_in_is_for_the_owner_and_is_throttled(make_user, settings):
    owner_user, member = make_user(role=Role.OWNER), make_user()

    def sign_in(email, password=PASSWORD):
        return Client().post(
            "/admin/login/", {"username": email, "password": password}, HTTP_HOST=HOST
        )

    assert sign_in(owner_user.email).status_code == 302
    # A member's correct password is answered exactly like a wrong one.
    refused = sign_in(member.email)
    wrong = sign_in(owner_user.email, "not the password")
    assert refused.status_code == wrong.status_code == 200
    assert b"Please enter the correct" in refused.content
    assert b"Please enter the correct" in wrong.content
    assert LoginThrottle.objects.exists(), "failures here count like failures in the app"

    for _ in range(settings.LOGIN_MAX_FAILURES_PER_EMAIL_AND_IP):
        sign_in(owner_user.email, "not the password")
    blocked = sign_in(owner_user.email)
    assert b"Too many failed sign-in attempts" in blocked.content
    assert blocked.status_code == 200


def test_no_per_user_table_is_registered():
    registered = set(site._registry)
    assert registered, "nothing is registered at all"
    for model in registered:
        assert not issubclass(model, TenantModel), f"{model.__name__} is per-user data"
        assert model is not User
    assert {model.__name__ for model in registered} == {
        "Company",
        "JobPosting",
        "SourceState",
        "SourceRun",
        "TaskRun",
        "TransitStop",
    }


def _admin_views(patterns=None, prefix=""):
    patterns = get_resolver("config.urls_admin").url_patterns if patterns is None else patterns
    for entry in patterns:
        if isinstance(entry, URLResolver):
            yield from _admin_views(entry.url_patterns, prefix + str(entry.pattern))
        elif isinstance(entry, URLPattern):
            yield prefix + str(entry.pattern), entry.callback


def test_a_shared_row_that_peoples_rows_point_at_cannot_be_deleted_here(make_user, rf):
    """The admin sees one person's rows at most, and a delete cascades through what it sees.
    Deleting a shared row would be refused by the database on the first other person's row
    pointing at it, half-way through. Such rows are switched off or closed instead."""
    request = rf.get("/admin/")
    request.user = make_user(role=Role.OWNER)
    pointed_at = {
        field.related_model
        for model in apps.get_models()
        if issubclass(model, TenantModel)
        for field in model._meta.get_fields()
        if field.many_to_one
        and not issubclass(field.related_model, TenantModel)
        and field.related_model is not User
    }
    assert Company in pointed_at, "the test found nothing to check"
    deletable = sorted(
        model._meta.label
        for model in pointed_at
        if model in site._registry and site._registry[model].has_delete_permission(request)
    )
    assert deletable == []


def test_every_admin_route_states_that_the_guest_may_not_call_it():
    views = dict(_admin_views())
    assert len(views) > 20, "the walk did not reach the admin's own routes"
    for pattern, view in views.items():
        expected = DemoAccess.READABLE if pattern == "health" else DemoAccess.DENIED
        assert getattr(view, "_demo_access", None) == expected, pattern


def test_the_owner_edits_the_catalog_and_reads_the_records(owner):
    added = owner.post(
        "/admin/companies/company/add/",
        {
            "name": "Example Corp",
            "site": "https://example.org",
            "ats_type": "greenhouse",
            "ats_slug": "examplecorp",
            "email_domains": "[]",
            "tags": '["fintech"]',
            "active": "on",
            "offices-TOTAL_FORMS": "1",
            "offices-INITIAL_FORMS": "0",
            "offices-0-address": "100 Example Street, Toronto",
            "offices-0-city": "Toronto",
            "offices-0-latitude": "43.648000",
            "offices-0-longitude": "-79.380000",
            "offices-0-geocode_source": "manual",
            # The searches on the map and the lookups on the site are listed read-only; the page
            # still sends their forms' counts.
            "office_searches-TOTAL_FORMS": "0",
            "office_searches-INITIAL_FORMS": "0",
            "office_lookups-TOTAL_FORMS": "0",
            "office_lookups-INITIAL_FORMS": "0",
        },
        HTTP_HOST=HOST,
    )
    assert added.status_code == 302, added.content[:2000]
    company = Company.objects.get()
    assert (company.tags, company.offices.get().city) == (["fintech"], "Toronto")
    assert LogEntry.objects.count() == 1

    listing = on_admin(owner, "/admin/companies/company/")
    assert b"Example Corp" in listing.content
    for path in (
        "/admin/postings/jobposting/",
        "/admin/sources/sourcestate/",
        "/admin/sources/sourcerun/",
        "/admin/operations/taskrun/",
    ):
        assert on_admin(owner, path).status_code == 200
    # A company is switched off, never deleted: other people's rows point at it.
    assert on_admin(owner, f"/admin/companies/company/{company.pk}/delete/").status_code == 403
    # Records the app writes are read here, not made or changed.
    assert on_admin(owner, "/admin/sources/sourcerun/add/").status_code == 403
    assert on_admin(owner, "/admin/postings/jobposting/add/").status_code == 403


def test_a_companys_count_is_of_its_own_board(owner):
    # As on the Companies page: a search result attached to the company is not the board's.
    company = Company.objects.create(name="Example Corp", ats_type="ashby", ats_slug="examplecorp")
    now = timezone.now()
    for source, source_id in [("ashby", "1"), ("ashby", "2"), ("adzuna", "1")]:
        JobPosting.objects.create(
            source=source, source_id=source_id, company=company, title="A job",
            first_seen_at=now, last_seen_at=now,
        )  # fmt: skip

    listing = on_admin(owner, "/admin/companies/company/")
    assert b'<td class="field-open_postings">2</td>' in listing.content


def test_the_two_actions(owner):
    later = timezone.now() + timezone.timedelta(hours=5)
    company = Company.objects.create(
        name="Example Corp", ats_type="lever", ats_slug="examplecorp", next_poll_at=later
    )
    state = SourceState.objects.create(
        source="lever", paused_at=timezone.now(), paused_until=later, pause_reason="http_429",
        consecutive_failures=3,
    )  # fmt: skip

    def act(path, action, pk):
        return owner.post(path, {"action": action, "_selected_action": [pk]}, HTTP_HOST=HOST)

    assert act("/admin/companies/company/", "read_now", company.pk).status_code == 302
    company.refresh_from_db()
    assert company.next_poll_at is None
    assert act("/admin/sources/sourcestate/", "end_pause", state.pk).status_code == 302
    state.refresh_from_db()
    assert (state.paused_until, state.pause_reason, state.consecutive_failures) == (None, "", 0)


def test_no_admin_page_shows_anyones_own_data(make_user, client_for):
    owner_user, member = make_user(role=Role.OWNER), make_user()
    canaries = plant(owner_user) + plant(member)
    client = client_for(owner_user)
    paths = ["/admin/", "/admin/companies/", "/admin/postings/", "/admin/sources/"]
    paths += [
        f"/admin/{model._meta.app_label}/{model._meta.model_name}/" for model in site._registry
    ]
    for path in paths:
        page = on_admin(client, path)
        assert page.status_code == 200, path
        text = page.content.decode()
        for canary in canaries:
            assert canary not in text, f"{path} shows per-user data"
