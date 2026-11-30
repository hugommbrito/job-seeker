"""The consistency audit: where the bank and the documents read into it disagree on a role."""

from __future__ import annotations

import pytest

from apps.accounts.models import Role
from apps.experience import audit
from apps.experience.audit import RoleView, Source
from apps.experience.models import ExperienceImport, ExperienceRole, ImportKind, ImportStatus
from apps.tenancy.context import tenant_context

JSON = "application/json"


def _view(source: str, title: str, organisation: str = "Example Corp", **dates) -> RoleView:
    return RoleView(
        Source(source, source),
        dates.pop("education", False),
        title,
        organisation,
        dates.get("started", ""),
        dates.get("ended", ""),
        dates.get("is_current", False),
    )


def _fields(found):
    return [(difference.field, [value for _, value in difference.values]) for difference in found]


# --- What counts as a difference


def test_a_start_month_that_differs_is_a_difference():
    found = audit.differences(
        [
            _view("bank", "Analyst", started="2021-03", ended="2023-06"),
            _view("cv", "Analyst", started="2021-05", ended="2023-06"),
        ]
    )
    assert _fields(found) == [("started", ["Mar 2021", "May 2021"])]


def test_a_date_told_less_precisely_is_not_a_difference():
    found = audit.differences(
        [
            _view("bank", "Analyst", started="2021-03", ended="2023"),
            _view("cv", "Analyst", started="2021", ended="2023-06"),
        ]
    )
    assert found == []


def test_a_source_that_states_no_date_says_nothing_either_way():
    found = audit.differences(
        [_view("bank", "Analyst", started="2021-03"), _view("cv", "Analyst", started="")]
    )
    assert found == []


def test_current_in_one_source_and_ended_in_another_is_a_difference():
    found = audit.differences(
        [
            _view("bank", "Analyst", started="2021", is_current=True),
            _view("profile", "Analyst", started="2021", ended="2024-02"),
        ]
    )
    assert _fields(found) == [("ended", ["Present", "Feb 2024"])]


def test_a_title_that_differs_is_a_difference_and_spacing_or_case_is_not():
    found = audit.differences(
        [
            _view("bank", "Project Manager", started="2020"),
            _view("cv", "project  manager", started="2020"),
            _view("profile", "Technical Project Manager", started="2020"),
        ]
    )
    assert _fields(found) == [
        ("title", ["Project Manager", "project  manager", "Technical Project Manager"])
    ]


def test_two_documents_can_disagree_without_the_bank():
    found = audit.differences(
        [
            _view("cv", "MBA", "Example Business School", started="2018", education=True),
            _view("profile", "MBA", "Example Business School", started="2017", education=True),
        ]
    )
    assert _fields(found) == [("started", ["2018", "2017"])]


def test_two_roles_at_one_organisation_are_matched_apart():
    found = audit.differences(
        [
            _view("bank", "Developer", started="2015-01", ended="2017-12"),
            _view("bank", "Engineering Manager", started="2018-01", ended="2021-12"),
            _view("cv", "Engineering Manager", started="2018-01", ended="2021-12"),
            _view("cv", "Developer", started="2015-01", ended="2017-12"),
        ]
    )
    assert found == []


def test_the_organisation_is_matched_whatever_its_legal_form_or_case():
    found = audit.differences(
        [
            _view("bank", "Analyst", "Example Corp.", started="2021-03"),
            _view("cv", "Analyst", "EXAMPLE corp", started="2021-04"),
        ]
    )
    assert [difference.field for difference in found] == ["started"]


def test_a_degree_is_not_matched_with_a_job_at_the_same_place():
    found = audit.differences(
        [
            _view("bank", "Research Assistant", "Example University", started="2014"),
            _view("cv", "BSc", "Example University", started="2012", education=True),
        ]
    )
    assert found == []


def test_a_key_names_the_values_so_a_tick_does_not_survive_a_new_difference():
    first = audit.differences(
        [_view("bank", "Analyst", started="2021-03"), _view("cv", "Analyst", started="2021-05")]
    )
    second = audit.differences(
        [_view("bank", "Analyst", started="2021-04"), _view("cv", "Analyst", started="2021-05")]
    )
    assert first[0].key != second[0].key
    again = audit.differences(
        [_view("bank", "Analyst", started="2021-03"), _view("cv", "Analyst", started="2021-05")]
    )
    assert again[0].key == first[0].key


# --- Through the API


@pytest.fixture
def member(make_user):
    return make_user()


def _bank_and_cv(user_id: int) -> ExperienceRole:
    with tenant_context(user_id):
        role = ExperienceRole.objects.create(
            title="Analyst", organisation="Example Corp", started="2021-03", ended="2023-06"
        )
        ExperienceImport.objects.create(
            kind=ImportKind.CV,
            filename="cv.pdf",
            status=ImportStatus.SAVED,
            proposal={
                "roles": [
                    {
                        "kind": "work",
                        "title": "Analyst",
                        "organisation": "Example Corp",
                        "location": "",
                        "started": "2021-05",
                        "ended": "2023-06",
                        "is_current": False,
                        "issues": [],
                        "bullets": [],
                    }
                ]
            },
        )
    return role


@pytest.mark.django_db
def test_the_checklist_lists_each_difference_with_every_sources_value(member, client_for):
    _bank_and_cv(member.pk)
    body = client_for(member).get("/api/experience/audit").json()
    assert body["sources"][0] == "Your bank"
    assert body["sources"][1].startswith("CV · cv.pdf · ")
    [item] = body["items"]
    assert item["field"] == "started"
    assert item["organisation"] == "Example Corp"
    assert [value["value"] for value in item["values"]] == ["Mar 2021", "May 2021"]
    assert item["checked"] is False


@pytest.mark.django_db
def test_an_item_is_ticked_off_and_back(member, client_for):
    _bank_and_cv(member.pk)
    client = client_for(member)
    key = client.get("/api/experience/audit").json()["items"][0]["key"]
    ticked = client.post(
        "/api/experience/audit/marks", data={"key": key, "checked": True}, content_type=JSON
    )
    assert ticked.json()["items"][0]["checked"] is True
    untouched = client.get("/api/experience/audit").json()["items"][0]
    assert untouched["checked"] is True
    back = client.post(
        "/api/experience/audit/marks", data={"key": key, "checked": False}, content_type=JSON
    )
    assert back.json()["items"][0]["checked"] is False


@pytest.mark.django_db
def test_fixing_the_source_makes_the_difference_disappear(member, client_for):
    role = _bank_and_cv(member.pk)
    client = client_for(member)
    assert len(client.get("/api/experience/audit").json()["items"]) == 1
    fixed = client.patch(
        f"/api/experience/roles/{role.pk}", data={"started": "2021-05"}, content_type=JSON
    )
    assert fixed.status_code == 200
    assert client.get("/api/experience/audit").json()["items"] == []


@pytest.mark.django_db
def test_only_a_difference_that_is_there_can_be_ticked(member, client_for):
    response = client_for(member).post(
        "/api/experience/audit/marks", data={"key": "a" * 64, "checked": True}, content_type=JSON
    )
    assert response.status_code == 404


@pytest.mark.django_db
def test_the_guest_reads_the_checklist_and_cannot_tick(make_user, client_for):
    guest = make_user(role=Role.DEMO)
    _bank_and_cv(guest.pk)
    client = client_for(guest)
    key = client.get("/api/experience/audit").json()["items"][0]["key"]
    response = client.post(
        "/api/experience/audit/marks", data={"key": key, "checked": True}, content_type=JSON
    )
    assert response.status_code == 403
