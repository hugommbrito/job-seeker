"""The bank of screening answers: the person's own replies to the questions forms ask."""

from __future__ import annotations

import pytest

from apps.accounts.models import Role
from apps.cv.api import MAX_ANSWERS
from apps.cv.models import Answer
from apps.tenancy.context import tenant_context

pytestmark = pytest.mark.django_db

JSON = "application/json"


@pytest.fixture
def member(make_user):
    return make_user()


def test_answers_are_kept_changed_and_removed(member, client_for):
    client = client_for(member)
    created = client.post(
        "/api/cv/answers",
        data={"kind": "availability", "text": "Two weeks' notice.", "language": "en"},
        content_type=JSON,
    )
    assert created.status_code == 201
    answer = created.json()
    assert (answer["kind"], answer["question"]) == ("availability", "")

    changed = client.put(
        f"/api/cv/answers/{answer['id']}",
        data={"kind": "availability", "text": "Préavis de deux semaines.", "language": "fr"},
        content_type=JSON,
    )
    assert changed.json()["language"] == "fr"
    assert [item["text"] for item in client.get("/api/cv/answers").json()] == [
        "Préavis de deux semaines."
    ]
    assert client.delete(f"/api/cv/answers/{answer['id']}").status_code == 204
    assert client.get("/api/cv/answers").json() == []


def test_an_answer_needs_words_and_a_known_kind(member, client_for):
    client = client_for(member)
    assert client.post("/api/cv/answers", data={"text": " "}, content_type=JSON).status_code == 422
    response = client.post(
        "/api/cv/answers", data={"kind": "salary_history", "text": "x"}, content_type=JSON
    )
    assert response.status_code == 422


def test_the_bank_of_answers_is_bounded(member, client_for):
    with tenant_context(member.pk):
        Answer.objects.bulk_create([Answer(user=member, text="x") for _ in range(MAX_ANSWERS)])
    response = client_for(member).post("/api/cv/answers", data={"text": "y"}, content_type=JSON)
    assert response.status_code == 409


def test_the_guest_reads_answers_and_writes_none(make_user, client_for):
    client = client_for(make_user(role=Role.DEMO))
    assert client.get("/api/cv/answers").status_code == 200
    assert client.post("/api/cv/answers", data={"text": "y"}, content_type=JSON).status_code == 403
