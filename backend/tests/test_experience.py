"""The experience bank: roles and bullets a person enters and edits by hand."""

from __future__ import annotations

import pytest
from django.db import DatabaseError, connection, transaction

from apps.accounts.models import Role
from apps.experience import bank
from apps.experience.models import EvidenceLevel, ExperienceBullet, ExperienceRole
from apps.tenancy.context import tenant_context

pytestmark = pytest.mark.django_db

JSON = "application/json"


@pytest.fixture
def member(make_user):
    return make_user()


@pytest.fixture
def client(member, client_for):
    return client_for(member)


def _role(client, **fields):
    body = {"title": "Data Analyst", "organisation": "Example Corp", **fields}
    return client.post("/api/experience/roles", data=body, content_type=JSON)


def _bullet(client, role_id, **fields):
    body = {"text": "Built the weekly sales report", "evidence_level": "hands_on", **fields}
    return client.post(f"/api/experience/roles/{role_id}/bullets", data=body, content_type=JSON)


def _roles(client):
    return client.get("/api/experience/roles").json()


def test_a_role_and_its_bullets_are_listed_in_order(client):
    assert _roles(client) == []
    older = _role(client, started="2019", ended="2021-06").json()
    current = _role(client, title="Senior Analyst", started="2021-07", is_current=True).json()
    undated = _role(client, title="Volunteer tutor", kind="volunteer").json()
    assert current["kind"] == "work"
    assert current["bullets"] == []

    first = _bullet(client, current["id"], text="First").json()
    second = _bullet(client, current["id"], text="Second", evidence_level="led").json()
    assert (first["position"], second["position"]) == (0, 1)

    listed = _roles(client)
    # The current role first, then the latest start; no start date sorts last.
    assert [role["id"] for role in listed] == [current["id"], older["id"], undated["id"]]
    assert [bullet["text"] for bullet in listed[0]["bullets"]] == ["First", "Second"]
    assert listed[0]["bullets"][1]["evidence_level"] == "led"
    assert listed[1]["started"] == "2019"
    assert listed[1]["ended"] == "2021-06"


@pytest.mark.parametrize(
    "fields",
    [
        {"title": ""},
        {"organisation": " "},
        {"kind": "hobby"},
        {"started": "2021-13"},
        {"started": "March 2021"},
        {"started": "2021-03-15"},
        {"started": "2021-05", "ended": "2021-04"},
        {"started": "2022", "ended": "2021"},
        {"ended": "2021", "is_current": True},
        {"invented": "field"},
    ],
)
def test_a_role_that_makes_no_sense_is_refused(client, fields):
    assert _role(client, **fields).status_code == 422


def test_a_bare_year_is_read_generously(client):
    # "2021" to "2021-03" may be right: the year alone does not say which month.
    assert _role(client, started="2021", ended="2021-03").status_code == 201
    assert _role(client, started="2021-09", ended="2021").status_code == 201


def test_a_partial_update_is_checked_against_what_is_stored(client):
    role = _role(client, started="2020-01", ended="2021-01").json()
    url = f"/api/experience/roles/{role['id']}"
    # Each change alone is fine; with what is stored, it is not.
    refused = client.patch(url, data={"ended": "2019-12"}, content_type=JSON)
    assert refused.status_code == 422
    assert "before the start" in str(refused.json())
    assert client.patch(url, data={"is_current": True}, content_type=JSON).status_code == 422
    edited = client.patch(
        url, data={"ended": "", "is_current": True, "title": None}, content_type=JSON
    ).json()
    assert edited["is_current"] is True
    assert edited["ended"] == ""
    # An explicit null changes nothing.
    assert edited["title"] == "Data Analyst"
    assert edited["started"] == "2020-01"


def test_a_bullet_must_say_how_the_person_was_involved(client):
    role = _role(client).json()
    url = f"/api/experience/roles/{role['id']}/bullets"
    missing = client.post(url, data={"text": "Did a thing"}, content_type=JSON)
    assert missing.status_code == 422
    for body in (
        {"text": "", "evidence_level": "hands_on"},
        {"text": "x", "evidence_level": "watched"},
        {"text": "x", "evidence_level": "led", "skills": [""]},
        {"text": "x", "evidence_level": "led", "skills": ["s"] * 31},
        {"text": "x" * 1001, "evidence_level": "led"},
    ):
        assert client.post(url, data=body, content_type=JSON).status_code == 422
    assert _roles(client)[0]["bullets"] == []


def test_skills_and_metrics_are_kept_once_each(client):
    role = _role(client).json()
    bullet = _bullet(
        client,
        role["id"],
        skills=["SQL", " sql ", "Power  BI", "Excel"],
        metrics=["40% faster", "40% Faster"],
    ).json()
    assert bullet["skills"] == ["SQL", "Power BI", "Excel"]
    assert bullet["metrics"] == ["40% faster"]


def test_a_bullet_is_linked_only_to_the_users_own_tracks(client, make_user, client_for):
    track = client.post("/api/tracks", data={"name": "Mine"}, content_type=JSON).json()
    theirs = (
        client_for(make_user())
        .post("/api/tracks", data={"name": "Theirs"}, content_type=JSON)
        .json()
    )
    role = _role(client).json()

    refused = _bullet(client, role["id"], track_ids=[track["id"], theirs["id"]])
    assert refused.status_code == 422
    assert _roles(client)[0]["bullets"] == []

    bullet = _bullet(client, role["id"], track_ids=[track["id"]]).json()
    assert bullet["track_ids"] == [track["id"]]
    url = f"/api/experience/bullets/{bullet['id']}"
    assert (
        client.patch(url, data={"track_ids": [theirs["id"]]}, content_type=JSON).status_code == 422
    )

    # A link to a track that was removed later is not shown and does not block an edit.
    assert client.delete(f"/api/tracks/{track['id']}").status_code == 204
    assert _roles(client)[0]["bullets"][0]["track_ids"] == []
    edited = client.patch(url, data={"text": "Edited"}, content_type=JSON)
    assert edited.status_code == 200
    assert edited.json()["track_ids"] == []


def test_a_bullet_is_edited_and_moved(client):
    role = _role(client).json()
    ids = [_bullet(client, role["id"], text=text).json()["id"] for text in "abcd"]

    edited = client.patch(
        f"/api/experience/bullets/{ids[0]}",
        data={"text": "A", "evidence_level": "supervised"},
        content_type=JSON,
    ).json()
    assert (edited["text"], edited["evidence_level"]) == ("A", "supervised")

    moved = client.patch(
        f"/api/experience/bullets/{ids[3]}", data={"position": 1}, content_type=JSON
    ).json()
    assert moved["position"] == 1
    assert [bullet["text"] for bullet in _roles(client)[0]["bullets"]] == ["A", "d", "b", "c"]
    # Past the end means last, and the positions stay 0, 1, 2, ... with no gaps.
    client.patch(f"/api/experience/bullets/{ids[0]}", data={"position": 99}, content_type=JSON)
    bullets = _roles(client)[0]["bullets"]
    assert [bullet["text"] for bullet in bullets] == ["d", "b", "c", "A"]
    assert [bullet["position"] for bullet in bullets] == [0, 1, 2, 3]

    assert client.delete(f"/api/experience/bullets/{ids[1]}").status_code == 204
    assert [bullet["text"] for bullet in _roles(client)[0]["bullets"]] == ["d", "c", "A"]


def test_removing_a_role_removes_its_bullets(client, member):
    role = _role(client).json()
    _bullet(client, role["id"])
    assert client.delete(f"/api/experience/roles/{role['id']}").status_code == 204
    assert _roles(client) == []
    with tenant_context(member.pk):
        assert not ExperienceBullet.objects.exists()


def test_another_users_bank_is_out_of_reach(client, make_user, client_for):
    other = client_for(make_user())
    role = _role(other).json()
    bullet = _bullet(other, role["id"]).json()

    assert _roles(client) == []
    role_url = f"/api/experience/roles/{role['id']}"
    bullet_url = f"/api/experience/bullets/{bullet['id']}"
    assert client.patch(role_url, data={"title": "x"}, content_type=JSON).status_code == 404
    assert client.delete(role_url).status_code == 404
    assert _bullet(client, role["id"]).status_code == 404
    assert client.patch(bullet_url, data={"text": "x"}, content_type=JSON).status_code == 404
    assert client.delete(bullet_url).status_code == 404
    assert _roles(other)[0]["bullets"][0]["text"] == "Built the weekly sales report"


def test_the_guest_reads_its_bank_and_changes_nothing(make_user, client_for):
    guest = make_user(role=Role.DEMO)
    with tenant_context(guest.pk):
        role = bank.create_role(bank.RoleFields(title="Analyst", organisation="Example Corp"))
        bank.add_bullet(
            role, bank.BulletFields(text="A bullet", evidence_level=EvidenceLevel.HANDS_ON)
        )
    client = client_for(guest)
    assert _roles(client)[0]["bullets"][0]["text"] == "A bullet"
    assert _role(client).status_code == 403
    assert _bullet(client, role.pk).status_code == 403
    assert client.delete(f"/api/experience/roles/{role.pk}").status_code == 403
    # Refused, and still signed in.
    assert len(_roles(client)) == 1


def test_the_database_refuses_what_the_api_would_not_send(member):
    with tenant_context(member.pk):
        role = ExperienceRole.objects.create(title="Analyst", organisation="Example Corp")
        for change, constraint in (
            ({"started": "21-03"}, "experience_role_started_valid"),
            ({"ended": "2021-00"}, "experience_role_ended_valid"),
            ({"is_current": True, "ended": "2021"}, "experience_role_current_has_no_end"),
            ({"kind": "hobby"}, "experience_role_kind_valid"),
        ):
            with (
                pytest.raises(DatabaseError, match=f'violates check constraint "{constraint}"'),
                transaction.atomic(),
            ):
                ExperienceRole.objects.filter(pk=role.pk).update(**change)
        with (
            pytest.raises(
                DatabaseError,
                match='violates check constraint "experience_bullet_evidence_level_valid"',
            ),
            transaction.atomic(),
        ):
            ExperienceBullet.objects.create(role=role, text="x", evidence_level="watched")


def test_a_bullet_cannot_hang_from_another_users_role(member, make_user):
    other = make_user()
    with tenant_context(other.pk):
        theirs = ExperienceRole.objects.create(title="Theirs", organisation="Example Corp")

    def hang_it() -> None:
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(
                "INSERT INTO experience_experiencebullet "
                "(role_id, user_id, text, metrics, skills, track_ids, evidence_level, position, "
                "created_at, updated_at) "
                "VALUES (%s, %s, 'x', '[]', '[]', '[]', 'hands_on', 0, now(), now())",
                [theirs.pk, member.pk],
            )
            # The key is deferred like Django's own; this checks it now instead of at commit.
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")

    with (
        tenant_context(member.pk),
        pytest.raises(
            DatabaseError,
            match='foreign key constraint "experience_experiencebullet_role_id_same_tenant"',
        ),
    ):
        hang_it()
