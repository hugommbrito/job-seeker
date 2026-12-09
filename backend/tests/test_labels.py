"""Labels: the person's own answer on a sample of postings, given blind to the ranking's."""

from __future__ import annotations

import pytest

from apps.accounts.models import Role
from apps.postings.models import JobPosting
from apps.profiles.models import Profile
from apps.ranking import pipeline
from apps.ranking.models import GoldenLabel
from apps.tenancy.context import tenant_context
from tests.ranking_fixtures import TEXT, make_posting, rank_and_judge

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("no_waiting")]

JSON = "application/json"


@pytest.fixture
def client(person, client_for):
    return client_for(person)


@pytest.fixture
def ranked(person, company, gateway):
    """One posting judged, one waiting, one ruled out, and a snippet that is none of these."""
    with tenant_context(person.pk):
        Profile.objects.create(hard={"workplace_types": ["remote"]}, soft={"judged_per_day": 1})
    postings = {
        "judged": make_posting(company),
        "not_judged": make_posting(company, text=TEXT + "\nAnother one."),
        "ruled_out": make_posting(company, workplace_type="onsite"),
        "snippet": make_posting(company, text="First lines only", description_is_snippet=True),
    }
    rank_and_judge(person)
    return postings


def _sample(client, size=6):
    return client.get(f"/api/labels/sample?size={size}").json()


def _label(client, score_id, **body):
    return client.put(f"/api/labels/{score_id}", data=body, content_type=JSON)


def test_the_sample_draws_from_each_place_and_shows_nothing_of_the_ranking(client, ranked):
    sample = _sample(client)
    assert sample["per_stratum"] == 2
    assert sample["labelled"] == {"ruled_out": 0, "not_judged": 0, "judged": 0}
    by_stratum = {item["stratum"]: item for item in sample["items"]}
    assert {name: item["posting"]["id"] for name, item in by_stratum.items()} == {
        name: ranked[name].pk for name in ("ruled_out", "not_judged", "judged")
    }
    judged = by_stratum["judged"]
    assert judged["description_text"] == TEXT
    # Only the must-haves are asked about, in the posting's own words.
    assert judged["must_haves"] == [
        {"id": "r1", "quote": "3+ years of SQL"},
        {"id": "r2", "quote": "Hands-on experience building dashboards in Power BI"},
    ]
    assert by_stratum["ruled_out"]["must_haves"] == [], "never read, so nothing to ask about"
    # Blind: no score, no verdict, no reason for a ruling anywhere in what is sent.
    assert set(judged) == {"id", "posting", "description_text", "stratum", "must_haves", "label"}
    for word in ('"score"', "verdict", "eliminat", "breakdown", "similarity"):
        assert word not in client.get("/api/labels/sample?size=6").content.decode()


def test_a_label_is_kept_with_the_postings_words_and_where_it_stood(client, person, ranked):
    judged = next(item for item in _sample(client)["items"] if item["stratum"] == "judged")
    url = f"/api/labels/{judged['id']}"
    body = {
        "fit": 4,
        "requirements": [
            {"requirement_id": "r1", "verdict": "met"},
            {"requirement_id": "r2", "verdict": "partial"},
        ],
        "note": "Close to what I do now",
    }
    saved = client.put(url, data=body, content_type=JSON)
    assert saved.status_code == 200
    assert saved.json()["requirements"][1] == {
        "requirement_id": "r2",
        "quote": "Hands-on experience building dashboards in Power BI",
        "verdict": "partial",
    }
    # Changing it keeps one label, and where the posting stood when it was first labelled.
    JobPosting.objects.filter(pk=ranked["judged"].pk).update(
        closed_at=ranked["judged"].first_seen_at
    )
    again = client.put(url, data={"fit": 2}, content_type=JSON).json()
    assert (again["fit"], again["requirements"], again["note"]) == (2, [], "")
    with tenant_context(person.pk):
        label = GoldenLabel.objects.get()
        assert (label.fit, label.stratum, label.posting_id) == (2, "judged", ranked["judged"].pk)

    # A labelled posting stays in the sample, even closed, and counts toward its place.
    sample = _sample(client)
    assert sample["labelled"] == {"ruled_out": 0, "not_judged": 0, "judged": 1}
    assert sample["items"][0]["label"]["fit"] == 2

    assert client.delete(url).status_code == 204
    assert client.delete(url).status_code == 404
    assert _sample(client)["labelled"]["judged"] == 0


def test_a_label_is_held_to_the_scale_and_to_the_postings_own_must_haves(client, ranked):
    items = {item["stratum"]: item for item in _sample(client)["items"]}
    url = f"/api/labels/{items['judged']['id']}"
    for body in (
        {"fit": 0},
        {"fit": 6},
        {"fit": 3, "requirements": [{"requirement_id": "r1", "verdict": "unknown"}]},
        # r3 is a nice-to-have, and r9 is not in the posting at all.
        {"fit": 3, "requirements": [{"requirement_id": "r3", "verdict": "met"}]},
        {"fit": 3, "requirements": [{"requirement_id": "r9", "verdict": "met"}]},
    ):
        assert client.put(url, data=body, content_type=JSON).status_code == 422, body
    # One ruled out is labelled on fit alone: that is what tests the filter.
    ruled_out = client.put(
        f"/api/labels/{items['ruled_out']['id']}", data={"fit": 5}, content_type=JSON
    )
    assert ruled_out.status_code == 200
    assert _sample(client)["labelled"]["ruled_out"] == 1


def test_a_snippet_and_a_hidden_company_are_not_offered(client, person, company, ranked):
    offered = {item["posting"]["id"] for item in _sample(client, 90)["items"]}
    assert ranked["snippet"].pk not in offered
    with tenant_context(person.pk):
        from apps.ranking.models import PostingScore

        snippet = PostingScore.objects.get(posting=ranked["snippet"])
    assert (
        client.put(f"/api/labels/{snippet.pk}", data={"fit": 3}, content_type=JSON).status_code
        == 404
    )

    judged = next(item for item in _sample(client)["items"] if item["stratum"] == "judged")
    assert client.post(f"/api/feed/{judged['id']}/hide-company").status_code == 201
    # Hidden by choice: there is no filter to check. What a filter ruled out is still offered.
    assert [item["posting"]["id"] for item in _sample(client)["items"]] == [ranked["ruled_out"].pk]


def test_what_the_person_saved_or_set_aside_is_offered_first_where_the_ranking_had_it(
    client, person, company, gateway
):
    with tenant_context(person.pk):
        Profile.objects.create(soft={"judged_per_day": 4})
    postings = [make_posting(company, text=TEXT + f"\nNumber {number}.") for number in range(4)]
    rank_and_judge(person)
    rows = {
        item["posting"]["id"]: item["id"]
        for item in client.get("/api/feed?view=ranked").json()["items"]
    }
    assert len(rows) == 4
    # Saved; set aside for the kind of work; set aside for the company, which says nothing of
    # the posting; and one nobody answered.
    assert client.post(f"/api/feed/{rows[postings[1].pk]}/save").status_code == 201
    for posting, reason in ((postings[3], "wrong_role"), (postings[2], "company")):
        aside = client.put(
            f"/api/feed/{rows[posting.pk]}/dismissal", data={"reason": reason}, content_type=JSON
        )
        assert aside.status_code == 200
    # A ranking run takes the score off what was set aside; it was judged all the same.
    pipeline.rank(person.pk, None)

    judged = [item for item in _sample(client)["items"] if item["stratum"] == "judged"]
    assert {item["posting"]["id"] for item in judged} == {postings[1].pk, postings[3].pk}
    assert _label(client, rows[postings[3].pk], fit=1).status_code == 200
    with tenant_context(person.pk):
        assert GoldenLabel.objects.get().stratum == "judged"


def test_labels_are_nobody_elses_and_the_guest_gives_none(
    client,
    person,
    ranked,
    make_user,
    client_for,
):
    judged = next(item for item in _sample(client)["items"] if item["stratum"] == "judged")
    assert (
        client.put(f"/api/labels/{judged['id']}", data={"fit": 4}, content_type=JSON).status_code
        == 200
    )
    other = client_for(make_user())
    assert _sample(other) == {
        "items": [],
        "labelled": {"ruled_out": 0, "not_judged": 0, "judged": 0},
        "per_stratum": 2,
    }
    assert (
        other.put(f"/api/labels/{judged['id']}", data={"fit": 1}, content_type=JSON).status_code
        == 404
    )
    assert other.delete(f"/api/labels/{judged['id']}").status_code == 404
    guest = client_for(make_user(role=Role.DEMO))
    assert _sample(guest)["items"] == []
    assert (
        guest.put(f"/api/labels/{judged['id']}", data={"fit": 1}, content_type=JSON).status_code
        == 403
    )
    with tenant_context(person.pk):
        assert GoldenLabel.objects.get().fit == 4
