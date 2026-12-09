"""The feed: what a person sees of their ranking, and what they can do with a posting."""

from __future__ import annotations

import httpx2
import pytest

from apps.accounts.models import Role
from apps.applications.models import Application
from apps.companies.models import Company, CompanyOffice, OfficeSearch
from apps.geo import tasks as geo_tasks
from apps.llm.models import LlmCall
from apps.operations.models import TaskRun
from apps.postings.models import JobPosting
from apps.profiles.models import Profile, Watch
from apps.ranking import judging, pipeline
from apps.ranking.models import HiddenCompany, NeedsReview, PostingScore
from apps.sources.http import PoliteClient
from apps.tenancy.context import tenant_context
from tests.ranking_fixtures import TEXT, extracted, make_posting, nowhere, rank_and_judge

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("no_waiting")]

JSON = "application/json"
EMPTY = {
    "ranked": 0,
    "waiting": 0,
    "ruled_out": 0,
    "queued": 0,
    "per_day": 20,
    "snippets": 0,
    "items": [],
}


@pytest.fixture
def client(person, client_for):
    return client_for(person)


def _feed(client, view="ranked"):
    return client.get(f"/api/feed?view={view}").json()


def test_the_feed_shows_each_posting_with_what_explains_its_place(
    client,
    person,
    company,
    gateway,
):
    with tenant_context(person.pk):
        Profile.objects.create(hard={"workplace_types": ["remote"]}, soft={"judged_per_day": 1})
    judged = make_posting(company)
    waiting = make_posting(company, text=TEXT + "\nAnother one.")
    ruled_out = make_posting(company, workplace_type="onsite")
    rank_and_judge(person)

    ranked = _feed(client)
    assert (ranked["ranked"], ranked["waiting"], ranked["ruled_out"]) == (1, 1, 1)
    (item,) = ranked["items"]
    assert item["posting"]["id"] == judged.pk
    assert (item["posting"]["title"], item["posting"]["company_name"]) == (
        "Data Analyst",
        "Example Corp",
    )
    assert (item["stage"], item["track"], item["seniority"]) == ("judged", "Data analysis", "match")
    # The number comes with its parts, which add up to it...
    assert sum(item["breakdown"].values()) == pytest.approx(item["score"], abs=0.05)
    assert item["components"]["mustHaveCoverage"] == 0.75
    # ...and each requirement with the posting's own words, its verdict and why code changed it.
    assert [(r["id"], r["importance"], r["verdict"], r["flags"]) for r in item["requirements"]] == [
        ("r1", "must", "met", []),
        ("r2", "must", "partial", ["evidence_level"]),
        ("r3", "nice", "missing", []),
    ]
    assert item["requirements"][1]["quote"] == "Hands-on experience building dashboards in Power BI"
    assert item["risks"] == ["Asks for French, which is not in the evidence."]
    assert "description_text" not in item

    (later,) = _feed(client, "waiting")["items"]
    assert (later["posting"]["id"], later["stage"], later["score"]) == (
        waiting.pk,
        "filtered",
        None,
    )
    assert later["requirements"] == []
    (gone,) = _feed(client, "ruled_out")["items"]
    assert gone["posting"]["id"] == ruled_out.pk
    assert gone["eliminations"] == [{"reason": "workplace_type", "posting": "onsite"}]

    detail = client.get(f"/api/feed/{item['id']}").json()
    assert detail["description_text"] == TEXT
    assert detail["score"] == item["score"]


def test_a_posting_judged_another_kind_of_work_shows_its_words_and_what_that_took_off(
    client, person, company, gateway
):
    gateway.verdict = gateway.verdict.model_copy(update={"role": "different"})
    make_posting(company)
    rank_and_judge(person)
    (item,) = _feed(client)["items"]
    assert (item["role"], item["role_quote"]) == ("different", "Data Analyst")
    assert item["components"]["seniorityFit"] is None
    # Half is kept by default, so what was taken off is as much as what is left.
    assert item["breakdown"]["differentRole"] == pytest.approx(-item["score"], abs=0.02)
    assert sum(item["breakdown"].values()) == pytest.approx(item["score"], abs=0.05)


def test_the_waiting_list_numbers_each_posting_in_line_and_counts_the_snippets_apart(
    client, person, company, gateway
):
    with tenant_context(person.pk):
        Profile.objects.create(soft={"judged_per_day": 0})
    make_posting(company)
    make_posting(company, text=TEXT + "\nTwo.")
    make_posting(company, text=TEXT + "\nThree.", source="adzuna", description_is_snippet=True)
    rank_and_judge(person)

    waiting = _feed(client, "waiting")
    assert (waiting["waiting"], waiting["queued"], waiting["snippets"], waiting["per_day"]) == (
        3,
        2,
        1,
        0,
    )
    # The places read down the list, in the order judging will take them; a snippet is never
    # in line, since it is not judged until its whole text is added.
    places = [item["queue_position"] for item in waiting["items"]]
    assert [place for place in places if place is not None] == [1, 2]
    (snippet,) = [item for item in waiting["items"] if item["queue_position"] is None]
    assert snippet["not_evaluated"] == "snippet"
    with tenant_context(person.pk):
        assert [score.pk for score in judging.queue()] == [
            item["id"] for item in waiting["items"] if item["queue_position"] is not None
        ]
    # Elsewhere the place is not asked for.
    assert _feed(client, "ruled_out")["queued"] == 2


def test_focus_puts_a_companys_postings_first_or_last_in_line(client, person, company, gateway):
    with tenant_context(person.pk):
        Profile.objects.create(soft={"judged_per_day": 0})
    other = Company.objects.create(name="Second Corp", ats_type="lever", ats_slug="second")
    with tenant_context(person.pk):
        Watch.objects.create(company=other)
    mine = make_posting(company)
    theirs = make_posting(other, text=TEXT + "\nTwo.")
    rank_and_judge(person)

    def line():
        return [item["posting"]["id"] for item in _feed(client, "waiting")["items"]]

    with tenant_context(person.pk):
        watch = Watch.objects.get(company=other)
    focus = f"/api/watchlist/{watch.pk}"
    client.patch(focus, data={"focus": "more"}, content_type=JSON)
    assert line() == [theirs.pk, mine.pk]
    client.patch(focus, data={"focus": "less"}, content_type=JSON)
    assert line() == [mine.pk, theirs.pk]
    with tenant_context(person.pk):
        assert [score.posting_id for score in judging.queue()] == [mine.pk, theirs.pk]


def test_focus_and_own_tags_change_a_judged_score_at_once_and_ask_nothing(
    client, person, company, gateway
):
    with tenant_context(person.pk):
        Profile.objects.create(soft={"preferred_domains": ["payments"]})
    make_posting(company)
    rank_and_judge(person)
    (before,) = _feed(client)["items"]
    # The catalog says fintech, which is not a field the person named.
    assert before["components"]["domainMatch"] == 0.0
    calls = LlmCall.objects.count

    with tenant_context(person.pk):
        watch = Watch.objects.get(company=company)
        asked = calls()
    url = f"/api/watchlist/{watch.pk}"
    saved = client.patch(url, data={"tags": ["Payments", "payments"]}, content_type=JSON).json()
    assert saved["tags"] == ["payments"]
    (tagged,) = _feed(client)["items"]
    assert tagged["components"]["domainMatch"] == 1.0
    assert tagged["score"] > before["score"]

    client.patch(url, data={"focus": "more"}, content_type=JSON)
    (leaning,) = _feed(client)["items"]
    assert leaning["components"]["companyFocus"] == 1.0
    assert leaning["score"] > tagged["score"]
    assert sum(leaning["breakdown"].values()) == pytest.approx(leaning["score"], abs=0.05)
    with tenant_context(person.pk):
        assert calls() == asked, "a change of focus or tags asks the model nothing"


def test_a_closed_posting_leaves_the_feed(client, person, company, gateway):
    posting = make_posting(company)
    rank_and_judge(person)
    assert _feed(client)["ranked"] == 1
    JobPosting.objects.filter(pk=posting.pk).update(closed_at=posting.first_seen_at)
    assert _feed(client) == EMPTY


def test_unfollowing_takes_a_companys_postings_out_of_the_lists_and_keeps_what_was_said(
    client, person, company, gateway
):
    make_posting(company)
    make_posting(company, text=TEXT + "\nTwo.", location_text="Lisbon", workplace_type="onsite")
    with tenant_context(person.pk):
        Profile.objects.create(hard={"locations": ["Toronto"]})
    rank_and_judge(person)
    counts = _feed(client)
    assert (counts["ranked"], counts["ruled_out"]) == (1, 1)
    (item,) = counts["items"]
    _set_aside(client, item, "pay")

    with tenant_context(person.pk):
        Watch.objects.all().delete()
    assert _feed(client) == EMPTY
    assert _feed(client, "ruled_out")["items"] == []

    # Following again brings them back as they were, what the person said included.
    with tenant_context(person.pk):
        Watch.objects.create(company=company)
    back = {entry["id"]: entry for entry in _feed(client, "ruled_out")["items"]}[item["id"]]
    assert (back["dismissed_reason"], back["score"]) == ("pay", item["score"])


def test_saving_to_the_board_makes_an_application_with_its_own_copy(
    client,
    person,
    company,
    gateway,
):
    posting = make_posting(company, url="https://jobs.lever.co/examplecorp/abc")
    rank_and_judge(person)
    (item,) = _feed(client)["items"]

    saved = client.post(f"/api/feed/{item['id']}/save")
    assert saved.status_code == 201
    application = saved.json()
    assert (application["company_name"], application["role_title"], application["stage"]) == (
        "Example Corp",
        "Data Analyst",
        "saved",
    )
    assert (application["posting_url"], application["source"]) == (
        "https://jobs.lever.co/examplecorp/abc",
        "feed",
    )
    assert client.post(f"/api/feed/{item['id']}/save").status_code == 409
    # It is on the board now, not in the list of what is still to decide.
    assert _feed(client)["ranked"] == 0
    assert client.get(f"/api/feed/{item['id']}").json()["application_id"] == application["id"]

    # The copy is the application's own: what happens to the posting later does not reach it.
    JobPosting.objects.filter(pk=posting.pk).update(
        title="Rewritten", description_text="Rewritten.", closed_at=posting.first_seen_at
    )
    kept = client.get(f"/api/applications/{application['id']}").json()
    assert kept["role_title"] == "Data Analyst"
    assert kept["posting_snapshot"]["description"] == TEXT
    assert kept["posting_snapshot"]["ranking"]["score"] == item["score"]
    with tenant_context(person.pk):
        assert Application.objects.count() == 1


def test_deleting_the_application_puts_the_posting_back_in_the_list(
    client,
    person,
    company,
    gateway,
):
    make_posting(company)
    rank_and_judge(person)
    (item,) = _feed(client)["items"]
    application = client.post(f"/api/feed/{item['id']}/save").json()
    assert _feed(client)["ranked"] == 0

    assert client.delete(f"/api/applications/{application['id']}").status_code == 204
    (back,) = _feed(client)["items"]
    assert (back["id"], back["application_id"], back["score"]) == (item["id"], None, item["score"])
    assert client.post(f"/api/feed/{item['id']}/save").status_code == 201


def _set_aside(client, item, reason=None):
    body = {} if reason is None else {"reason": reason}
    return client.put(f"/api/feed/{item['id']}/dismissal", data=body, content_type=JSON)


def test_a_posting_set_aside_is_ruled_out_at_once_with_the_reason_and_comes_back_with_its_score(
    client, person, company, gateway
):
    make_posting(company)
    make_posting(company, text=TEXT + "\nA second one.")
    rank_and_judge(person)
    (item, other) = _feed(client)["items"]
    with tenant_context(person.pk):
        calls = LlmCall.objects.count()

    aside = _set_aside(client, item, "wrong_role")
    assert aside.status_code == 200
    assert aside.json()["eliminations"] == [{"reason": "dismissed", "why": "wrong_role"}]
    assert (aside.json()["dismissed_reason"], aside.json()["score"]) == (
        "wrong_role",
        item["score"],
    )
    counts = _feed(client, "ruled_out")
    assert (counts["ranked"], counts["ruled_out"]) == (1, 1)
    assert counts["items"][0]["id"] == item["id"]
    # Asked again, only the reason changes: when it was set aside stays.
    again = _set_aside(client, item).json()
    assert again["eliminations"] == [{"reason": "dismissed"}]
    assert (again["dismissed_reason"], again["dismissed_at"]) == ("", aside.json()["dismissed_at"])
    assert _set_aside(client, item, "vibes").status_code == 422

    # A ranking run keeps it out, and takes its score off like any posting ruled out.
    pipeline.rank(person.pk, None)
    (kept,) = _feed(client, "ruled_out")["items"]
    assert (kept["eliminations"], kept["score"]) == ([{"reason": "dismissed"}], None)
    assert judging.judge(person.pk, nowhere())["judged"] == 0, "not judged a second time"

    # Put back: the score its stored verdicts make, at once, with no model call.
    back = client.delete(f"/api/feed/{item['id']}/dismissal")
    assert back.status_code == 200
    assert (back.json()["eliminated"], back.json()["dismissed_at"]) == (False, None)
    ranked = {entry["id"]: entry["score"] for entry in _feed(client)["items"]}
    assert ranked == pytest.approx({item["id"]: item["score"], other["id"]: other["score"]})
    with tenant_context(person.pk):
        assert LlmCall.objects.count() == calls
    assert client.delete(f"/api/feed/{item['id']}/dismissal").status_code == 409


def test_a_posting_on_the_board_or_ruled_out_by_a_filter_is_not_set_aside(
    client, person, company, gateway
):
    make_posting(company)
    make_posting(company, text=TEXT + "\nTwo.", workplace_type="onsite")
    with tenant_context(person.pk):
        Profile.objects.create(hard={"workplace_types": ["remote"]})
    rank_and_judge(person)
    (item,) = _feed(client)["items"]
    (ruled_out,) = _feed(client, "ruled_out")["items"]

    assert _set_aside(client, ruled_out, "pay").status_code == 409
    assert client.post(f"/api/feed/{item['id']}/save").status_code == 201
    assert _set_aside(client, item, "pay").status_code == 409
    with tenant_context(person.pk):
        assert not PostingScore.objects.filter(dismissed_at__isnull=False).exists()


def test_a_company_hidden_and_shown_again_leaves_a_posting_set_aside_where_it_was(
    client, person, company, gateway
):
    make_posting(company)
    make_posting(company, text=TEXT + "\nA second one.")
    rank_and_judge(person)
    (item, other) = _feed(client)["items"]
    assert _set_aside(client, item, "seniority").status_code == 200

    assert client.post(f"/api/feed/{other['id']}/hide-company").status_code == 201
    (listed,) = client.get("/api/hidden-companies").json()
    assert client.delete(f"/api/hidden-companies/{listed['id']}").status_code == 204
    after = {entry["id"]: entry["eliminations"] for entry in _feed(client, "ruled_out")["items"]}
    assert after == {item["id"]: [{"reason": "dismissed", "why": "seniority"}]}
    assert [entry["id"] for entry in _feed(client)["items"]] == [other["id"]]


def test_hiding_a_company_removes_its_postings_at_once_and_only_for_that_person(
    client,
    person,
    company,
    gateway,
    make_user,
    client_for,
):
    other = make_user()
    with tenant_context(other.pk):
        Watch.objects.create(company=company)
    make_posting(company)
    make_posting(company, text=TEXT + "\nA second one.")
    rank_and_judge(person)
    pipeline.rank(other.pk, None)
    (first, _second) = _feed(client)["items"]

    hidden = client.post(f"/api/feed/{first['id']}/hide-company")
    assert hidden.status_code == 201
    assert hidden.json()["name"] == "Example Corp"
    assert client.post(f"/api/feed/{first['id']}/hide-company").status_code == 409
    after = _feed(client, "ruled_out")
    assert (after["ranked"], after["ruled_out"]) == (0, 2)
    assert {tuple(item["eliminations"][0].items()) for item in after["items"]} == {
        (("reason", "hidden_company"),)
    }
    # Somebody else still sees the company, and a ranking run keeps it hidden for this person.
    assert _feed(client_for(other), "waiting")["waiting"] == 2
    pipeline.rank(person.pk, None)
    assert _feed(client)["ruled_out"] == 2

    (listed,) = client.get("/api/hidden-companies").json()
    assert client.delete(f"/api/hidden-companies/{listed['id']}").status_code == 204
    pipeline.rank(person.pk, None)
    assert _feed(client, "ruled_out")["ruled_out"] == 0
    with tenant_context(person.pk):
        assert not HiddenCompany.objects.exists()


def test_a_company_shown_again_gives_its_postings_back_at_once_with_their_scores(
    client, person, company, gateway
):
    with tenant_context(person.pk):
        Profile.objects.create(soft={"judged_per_day": 2})
    for number in range(3):
        make_posting(company, text=TEXT + f"\nPosting number {number}.")
    rank_and_judge(person)
    before = _feed(client)
    assert (before["ranked"], before["waiting"]) == (2, 1)
    scores = {item["id"]: item["score"] for item in before["items"]}
    with tenant_context(person.pk):
        judged_at = dict(PostingScore.objects.values_list("pk", "judged_at"))
        calls = LlmCall.objects.count()

    assert client.post(f"/api/feed/{before['items'][0]['id']}/hide-company").status_code == 201
    # A ranking run while the company is hidden takes the score off what is ruled out.
    pipeline.rank(person.pk, None)
    hidden = _feed(client, "ruled_out")
    assert (hidden["ranked"], hidden["waiting"], hidden["ruled_out"]) == (0, 0, 3)
    assert all(item["score"] is None for item in hidden["items"])

    (listed,) = client.get("/api/hidden-companies").json()
    assert client.delete(f"/api/hidden-companies/{listed['id']}").status_code == 204
    # No ranking run since, and no model call: the verdicts were still here.
    after = _feed(client)
    assert (after["ranked"], after["waiting"], after["ruled_out"]) == (2, 1, 0)
    assert {item["id"]: item["score"] for item in after["items"]} == pytest.approx(scores)
    assert all(item["stage"] == "judged" for item in after["items"])
    with tenant_context(person.pk):
        assert LlmCall.objects.count() == calls
        # Nor a turn of the day's allowance: nothing was judged a second time.
        assert dict(PostingScore.objects.values_list("pk", "judged_at")) == judged_at
    assert judging.judge(person.pk, nowhere())["judged"] == 0, "the day's two are still used"


def test_a_company_shown_again_is_filtered_like_any_other_and_another_stays_hidden(
    client, person, company, gateway
):
    second = Company.objects.create(
        name="Second Example Ltd", ats_type="lever", ats_slug="secondexample"
    )
    with tenant_context(person.pk):
        Watch.objects.create(company=second)
    junior = make_posting(company, text=TEXT + "\nThis is a junior position.")
    theirs = make_posting(second, text=TEXT + "\nAt the second company.")
    gateway.extraction = extracted(seniority="junior", seniority_quote="This is a junior position.")
    rank_and_judge(person)
    rows = {item["posting"]["id"]: item["id"] for item in _feed(client)["items"]}
    for posting in (junior, theirs):
        assert client.post(f"/api/feed/{rows[posting.pk]}/hide-company").status_code == 201
    # Meanwhile the person narrowed their filters, and the first posting's reading says junior.
    with tenant_context(person.pk):
        Profile.objects.create(hard={"seniority": ["senior"]})

    hidden = {entry["name"]: entry["id"] for entry in client.get("/api/hidden-companies").json()}
    assert client.delete(f"/api/hidden-companies/{hidden['Example Corp']}").status_code == 204
    after = _feed(client, "ruled_out")
    assert {
        item["posting"]["id"]: [entry["reason"] for entry in item["eliminations"]]
        for item in after["items"]
    } == {junior.pk: ["seniority"], theirs.pk: ["hidden_company"]}
    assert _feed(client)["ranked"] == 0


def test_showing_a_company_again_does_not_fail_on_weights_the_scorer_does_not_know(
    client, person, company, gateway
):
    make_posting(company)
    rank_and_judge(person)
    (item,) = _feed(client)["items"]
    assert client.post(f"/api/feed/{item['id']}/hide-company").status_code == 201
    with tenant_context(person.pk):
        Profile.objects.create(soft={"weights": {"vibes": 10}})

    (listed,) = client.get("/api/hidden-companies").json()
    assert client.delete(f"/api/hidden-companies/{listed['id']}").status_code == 204
    # No longer hidden; its posting waits, like everything else, for settings that can be read.
    assert client.get("/api/hidden-companies").json() == []
    with tenant_context(person.pk):
        assert PostingScore.objects.get().eliminated is True


def test_an_office_nobody_could_locate_is_settled_by_the_person(
    client,
    person,
    company,
    gateway,
):
    make_posting(company, workplace_type="hybrid")
    rank_and_judge(person)
    (review,) = client.get("/api/reviews").json()
    assert (review["kind"], review["detail"], review["posting"]["title"]) == (
        "office_unknown",
        "Toronto, ON",
        "Data Analyst",
    )

    url = f"/api/reviews/{review['id']}/office"
    half = {"address": "100 Example Street", "city": "Toronto", "latitude": "43.6452"}
    assert client.post(url, data=half, content_type=JSON).status_code == 422
    office = {**half, "longitude": "-79.3806"}
    assert client.post(url, data=office, content_type=JSON).status_code == 204
    stored = CompanyOffice.objects.get()
    assert (stored.company, stored.city, stored.geocode_source) == (company, "Toronto", "manual")
    assert stored.verified_on is not None
    assert client.get("/api/reviews").json() == []
    assert client.post(url, data=office, content_type=JSON).status_code == 404, "settled once"

    # The office is the company's now: the next score uses it, with no model asked.
    with tenant_context(person.pk):
        Profile.objects.create(home_latitude=43.6452, home_longitude=-79.3806)
    judging.rescore(person.pk)
    assert _feed(client)["items"][0]["components"]["commuteDistance"] == 1


def test_a_review_can_be_dismissed_and_is_nobody_elses(
    client,
    person,
    company,
    gateway,
    make_user,
    client_for,
):
    make_posting(company, workplace_type="onsite")
    rank_and_judge(person)
    (review,) = client.get("/api/reviews").json()
    other = client_for(make_user())
    assert other.get("/api/reviews").json() == []
    assert other.post(f"/api/reviews/{review['id']}/dismiss").status_code == 404
    assert client.post(f"/api/reviews/{review['id']}/dismiss").status_code == 204
    assert client.get("/api/reviews").json() == []
    with tenant_context(person.pk):
        assert NeedsReview.objects.get().resolved_at is not None


def test_an_office_is_asked_about_once_for_every_posting_in_its_city(
    client,
    person,
    company,
    gateway,
):
    for n in range(3):
        make_posting(company, text=f"{TEXT}\nRole {n}.", workplace_type="hybrid")
    make_posting(
        company, text=f"{TEXT}\nWest.", location_text="Vancouver, BC", workplace_type="onsite"
    )
    rank_and_judge(person)

    questions = client.get("/api/reviews").json()
    assert sorted((q["city"], len(q["postings"])) for q in questions) == [
        ("Toronto", 3),
        ("Vancouver", 1),
    ]
    toronto = next(q for q in questions if q["city"] == "Toronto")
    assert toronto["address"] == ""

    office = {"address": "100 Example Street", "city": "Toronto"}
    url = f"/api/reviews/{toronto['id']}/office"
    assert client.post(url, data=office, content_type=JSON).status_code == 204
    # One answer settles the three postings, and not the one in another city.
    (left,) = client.get("/api/reviews").json()
    assert left["city"] == "Vancouver"
    with tenant_context(person.pk):
        assert NeedsReview.objects.filter(resolved_at__isnull=False).count() == 3

    # Skipping is for the whole question too.
    assert client.post(f"/api/reviews/{left['id']}/dismiss").status_code == 204
    assert client.get("/api/reviews").json() == []


def test_an_address_another_posting_quotes_is_used_before_the_person_is_asked(
    client,
    person,
    company,
    gateway,
    settings,
):
    address = "100 Example Street, Toronto, ON"
    gateway.extraction = extracted(office_address=address)
    make_posting(company, text=f"{TEXT}\nOur office: {address}.", workplace_type="hybrid")
    make_posting(company, text=f"{TEXT}\nAnother role.", workplace_type="hybrid")
    rank_and_judge(person)

    # The quoted address became the company's office in that city, once, for the geocoder.
    stored = CompanyOffice.objects.get()
    assert (stored.address, stored.city, stored.latitude, stored.geocode_source) == (
        address,
        "Toronto",
        None,
        "",
    )
    # With no geocoder, only coordinates are missing: the question comes with the address.
    settings.GEOCODER = ""
    (question,) = client.get("/api/reviews").json()
    assert (question["address"], question["city"], len(question["postings"])) == (
        address,
        "Toronto",
        2,
    )
    # With one, the office is being placed and nobody is asked.
    settings.GEOCODER = "nominatim"
    assert client.get("/api/reviews").json() == []

    # An answer completes that office instead of adding a second one in the same city.
    settings.GEOCODER = ""
    office = {"address": address, "city": "Toronto", "latitude": "43.6452", "longitude": "-79.3806"}
    url = f"/api/reviews/{question['id']}/office"
    assert client.post(url, data=office, content_type=JSON).status_code == 204
    stored = CompanyOffice.objects.get()
    assert (stored.latitude is not None, stored.geocode_source) == (True, "manual")


def test_an_address_for_another_city_is_not_taken_for_the_postings_office(
    client,
    person,
    company,
    gateway,
):
    address = "1 Head Office Road, Montreal, QC"
    gateway.extraction = extracted(office_address=address)
    make_posting(company, text=f"{TEXT}\nHead office: {address}.", workplace_type="hybrid")
    rank_and_judge(person)
    assert not CompanyOffice.objects.exists()
    (question,) = client.get("/api/reviews").json()
    assert (question["city"], question["address"]) == ("Toronto", "")


MAP_PLACE = {
    "lat": "43.6455",
    "lon": "-79.3810",
    "category": "office",
    "name": "Example",
    "osm_type": "node",
    "osm_id": 123,
    "address": {"house_number": "100", "road": "Example Street", "city": "Toronto"},
}


def _map_answering(monkeypatch, answer):
    """Has the worker's geocoder answer from here, and returns what it was asked."""
    asked = []

    def handler(request):
        asked.append(request.url.params["q"])
        return httpx2.Response(200, json=answer)

    monkeypatch.setattr(
        geo_tasks,
        "PoliteClient",
        lambda: PoliteClient(transport=httpx2.MockTransport(handler), sleep=lambda _seconds: None),
    )
    return asked


def test_the_map_is_searched_for_an_office_nobody_could_place_and_its_find_is_offered(
    client, person, company, gateway, settings, monkeypatch
):
    make_posting(company, workplace_type="hybrid")
    make_posting(company, text=f"{TEXT}\nAnother role.", workplace_type="hybrid")
    rank_and_judge(person)
    (question,) = client.get("/api/reviews").json()
    assert question["suggestion"] is None

    settings.GEOCODER = "nominatim"
    asked = _map_answering(monkeypatch, [MAP_PLACE])
    geo_tasks.locate_company_offices()
    # One search for the company and city, however many postings wait on it.
    assert asked == ["Example Corp, Toronto"]
    assert TaskRun.objects.get().counts["suggested"] == 1
    # What the map found is offered with a link to check it, and is nobody's office yet.
    assert not CompanyOffice.objects.exists()
    (question,) = client.get("/api/reviews").json()
    assert question["suggestion"] == {
        "name": "Example",
        "address": "100 Example Street",
        "latitude": 43.6455,
        "longitude": -79.381,
        "link": "https://www.openstreetmap.org/node/123",
    }
    geo_tasks.locate_company_offices()
    assert len(asked) == 1, "searched for once"

    # The person confirms it, and only then is it the company's office.
    found = question["suggestion"]
    office = {
        "address": found["address"],
        "city": "Toronto",
        "latitude": str(found["latitude"]),
        "longitude": str(found["longitude"]),
    }
    url = f"/api/reviews/{question['id']}/office"
    assert client.post(url, data=office, content_type=JSON).status_code == 204
    assert CompanyOffice.objects.get().geocode_source == "manual"
    assert client.get("/api/reviews").json() == []


def test_the_map_is_not_searched_for_a_question_already_being_answered(
    client, person, company, gateway, settings, monkeypatch
):
    make_posting(company, workplace_type="hybrid")
    rank_and_judge(person)
    settings.GEOCODER = "nominatim"
    # An address is on record and waits for the geocoder: that is asked about, not the name.
    CompanyOffice.objects.create(company=company, address="100 Example Street", city="Toronto")
    asked = _map_answering(monkeypatch, [MAP_PLACE])
    geo_tasks.locate_company_offices()
    assert asked == ["100 Example Street"]
    assert not OfficeSearch.objects.exists()
    assert client.get("/api/reviews").json() == []


def test_an_address_the_map_could_not_place_is_said_so_and_a_word_is_not_an_address(
    client, person, company, gateway, settings
):
    make_posting(company, workplace_type="hybrid")
    rank_and_judge(person)
    (question,) = client.get("/api/reviews").json()
    assert (question["address"], question["address_not_found"]) == ("", False)
    url = f"/api/reviews/{question['id']}/office"
    # Without coordinates, a word such as "Unknown" would only come back as the same question.
    unknown = {"address": "Unknown", "city": "Toronto"}
    response = client.post(url, data=unknown, content_type=JSON)
    assert response.status_code == 422
    assert "number" in response.json()["detail"]
    assert not CompanyOffice.objects.exists()

    settings.GEOCODER = "nominatim"
    CompanyOffice.objects.create(
        company=company, address="1 Nowhere Lane", city="Toronto", geocode_source="not_found"
    )
    (question,) = client.get("/api/reviews").json()
    assert (question["address"], question["address_not_found"]) == ("1 Nowhere Lane", True)


def test_a_question_answered_elsewhere_is_no_longer_asked(client, person, company, gateway):
    make_posting(company, workplace_type="onsite")
    rank_and_judge(person)
    assert len(client.get("/api/reviews").json()) == 1
    # The owner placed the office in the admin, or another person answered.
    CompanyOffice.objects.create(
        company=company, address="100 Example Street", city="Toronto",
        latitude=43.6452, longitude=-79.3806, geocode_source="manual",
    )  # fmt: skip
    assert client.get("/api/reviews").json() == []


def test_another_persons_feed_is_out_of_reach_and_the_guests_is_empty(
    client,
    person,
    company,
    gateway,
    make_user,
    client_for,
):
    make_posting(company)
    rank_and_judge(person)
    (item,) = _feed(client)["items"]
    other = client_for(make_user())
    assert _feed(other) == EMPTY
    assert other.get(f"/api/feed/{item['id']}").status_code == 404
    assert other.post(f"/api/feed/{item['id']}/save").status_code == 404
    assert other.post(f"/api/feed/{item['id']}/hide-company").status_code == 404
    assert _set_aside(other, item, "pay").status_code == 404
    assert other.delete(f"/api/feed/{item['id']}/dismissal").status_code == 404

    guest = client_for(make_user(role=Role.DEMO))
    assert _feed(guest)["items"] == []
    assert guest.get("/api/reviews").json() == []
    assert guest.get("/api/hidden-companies").json() == []
    assert guest.post(f"/api/feed/{item['id']}/save").status_code == 403
    assert _set_aside(guest, item, "pay").status_code == 403
    with tenant_context(person.pk):
        assert PostingScore.objects.get().application_id is None
        assert PostingScore.objects.get().dismissed_at is None
