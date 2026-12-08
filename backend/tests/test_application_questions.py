"""An application form's questions: read from a paste or typed in, sorted by code, answered by
code from the person's facts or drafted from their bullets, and kept only when they say so."""

from __future__ import annotations

from datetime import date

import pytest
from django.db import IntegrityError, transaction

from apps.applications.models import Application
from apps.cv import facts as facts_module
from apps.cv.answering import DraftedAnswer, FormAnswers
from apps.cv.details import Details
from apps.cv.facts import Facts, Kept, SalaryFigure, WorkRight
from apps.cv.models import Answer, ApplicationForm, FormQuestion
from apps.cv.questions import ReadForm, ReadQuestion, topic_of
from apps.llm import gateway as gateway_module
from apps.llm.gateway import GatewayResult, Usage
from apps.llm.models import CallOutcome, LlmCall
from apps.llm.rebuild import rebuild
from apps.ranking.extraction import Extracted
from apps.ranking.judging import FitVerdict
from apps.tenancy.context import tenant_context
from tests.ranking_fixtures import TEXT

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("no_waiting")]

JSON = "application/json"
FACTS = {
    "residence": "Toronto, Ontario, Canada",
    "start": "Two weeks after an offer",
    "salaries": [{"currency": "cad", "period": "year", "amount": 90000}],
    "work_rights": [
        {"country": "Canada", "status": "citizen"},
        {"country": "United States", "status": "none", "needs_sponsorship": True},
    ],
}


# --- Sorting a question by its words


@pytest.mark.parametrize(
    ("label", "field_type", "topic"),
    [
        ("What is your desired annual salary (CAD)?", "number", "salary"),
        (
            "Which city, state or province do you plan on residing in while working for "
            "Example Corp?",
            "text",
            "location",
        ),
        ("Will you now or in the future require visa sponsorship?", "yes_no", "sponsorship"),
        ("Are you legally authorized to work in Canada?", "choice", "work_authorisation"),
        ("Are you willing to relocate to Toronto?", "yes_no", "relocation"),
        ("When can you start?", "text", "start_date"),
        ("LinkedIn Profile", "text", "links"),
        ("How did you hear about Example Corp?", "choice", "personal"),
        (
            "If you were referred by an Example Corp employee, please provide their name.",
            "text",
            "personal",
        ),
        (
            "Do you have an active offer deadline or another recruiting-process deadline we "
            "should be aware of?",
            "paragraph",
            "personal",
        ),
        ("Please let us know of any conferences you plan to attend.", "paragraph", "personal"),
        (
            "If hired, are you able to come to our office for in-person onboarding?",
            "choice",
            "personal",
        ),
        ("What specifically at Example Corp interests you?", "paragraph", "motivation"),
        ("Pourquoi voulez-vous rejoindre Example Corp ?", "paragraph", "motivation"),
        ("Quel est votre salaire souhaité ?", "number", "salary"),
        ("How do you use AI in your professional or personal life?", "paragraph", "experience"),
        (
            "What's the most complex system you designed and what review process did it undergo?",
            "paragraph",
            "experience",
        ),
        ("Gender", "choice", "demographic"),
        ("Are you a protected veteran?", "choice", "demographic"),
        ("Resume/CV", "file", "document"),
    ],
)
def test_code_sorts_a_question_by_its_words(label, field_type, topic):
    assert topic_of(label, "", field_type) == topic


# --- What code answers from the person's facts


def fill(label, *, field_type="text", options=(), topic=None, known=None, details=None, kept=()):
    question = facts_module.Question(
        topic=topic or topic_of(label, "", field_type),
        label=label,
        field_type=field_type,
        options=tuple(options),
    )
    return facts_module.fill(
        question,
        facts=known if known is not None else Facts.model_validate(FACTS),
        details=details or Details(),
        kept=list(kept),
        language="en",
    )


def test_a_salary_is_the_figure_in_the_currency_and_period_asked():
    assert fill("What is your desired annual salary (CAD)?").text == "CAD 90,000 per year"
    assert fill("Desired salary (CAD)", field_type="number").text == "90000"
    ranged = Facts(salaries=[SalaryFigure(currency="CAD", amount=90000, up_to=100000)])
    assert (
        fill("Salary expectations in CAD?", known=ranged).text == "CAD 90,000 to 100,000 per year"
    )
    french = facts_module.say_salary(ranged.salaries[0], "fr")
    assert french == "De 90\u00a0000 à 100\u00a0000 CAD par année"


def test_a_salary_is_never_converted_nor_guessed():
    other = fill("What is your desired salary in USD?")
    assert other.text == ""
    assert "never converted" in other.note
    hourly = fill("What is your expected hourly rate (CAD)?")
    assert hourly.text == ""
    assert "per hour" in hourly.note
    two = Facts(salaries=[SalaryFigure(amount=90000), SalaryFigure(currency="USD", amount=70000)])
    assert fill("What are your salary expectations?", known=two).text == ""
    one = fill("What are your salary expectations?")
    assert one.text == "CAD 90,000 per year"
    assert "names no currency" in one.note


def test_work_rights_follow_the_country_the_question_names():
    options = ["Yes", "No, I would need sponsorship"]
    assert fill("Are you legally authorized to work in Canada?", field_type="yes_no").text == "Yes"
    assert (
        fill(
            "Are you legally authorized to work in the US?", field_type="choice", options=options
        ).text
        == "No, I would need sponsorship"
    )
    # "us" is a pronoun, not the country.
    assert fill("Can you tell us whether you may work in Canada?", topic="work_authorisation").text
    assert fill("Will you require sponsorship to work in the U.S.?", field_type="yes_no").text == (
        "Yes"
    )
    assert fill("Will you require sponsorship to work in Canada?", field_type="yes_no").text == "No"
    elsewhere = fill("Are you authorized to work in the United Kingdom?", field_type="yes_no")
    assert elsewhere.text == ""
    assert "United Kingdom" in elsewhere.note
    unnamed = fill("Are you authorized to work in this country?", field_type="yes_no")
    assert unnamed.text == ""
    alone = Facts(work_rights=[WorkRight(country="Canada", status="permanent_resident")])
    assert fill("Are you authorized to work here?", known=alone).text == (
        "Yes, as a permanent resident."
    )


def test_where_and_when_come_from_the_persons_words():
    assert fill("Where do you live?", topic="location").text == "Toronto, Ontario, Canada"
    assert (
        fill(
            "Where do you live?",
            topic="location",
            known=Facts(),
            details=Details(location="Ottawa, ON"),
        ).text
        == "Ottawa, ON"
    )
    assert fill("When can you start?").text == "Two weeks after an offer"
    asked = fill("Can you start within two weeks?", field_type="yes_no", topic="start_date")
    assert asked.text == ""
    assert "Two weeks after an offer" in asked.note


def test_links_are_picked_by_site():
    details = Details(links=["https://www.linkedin.com/in/someone", "https://example.org"])
    assert fill("LinkedIn Profile", details=details).text == "https://www.linkedin.com/in/someone"
    assert fill("Portfolio or website", details=details).text == "https://example.org"
    missing = fill("GitHub", details=details)
    assert missing.text == ""
    assert "github.com" in missing.note


def test_a_missing_fact_falls_back_to_an_answer_the_person_kept():
    kept = [Kept(1, "salary", "Salary expectation", "Around 90k, open to discuss", "en")]
    filled = fill("What are your salary expectations?", known=Facts(), kept=kept)
    assert (filled.text, filled.source) == ("Around 90k, open to discuss", "saved")


def test_questions_only_the_person_can_answer_get_a_note_and_nothing_else():
    for label, field_type in (
        ("How did you hear about Example Corp?", "text"),
        ("Gender", "choice"),
        ("Resume/CV", "file"),
    ):
        filled = fill(label, field_type=field_type)
        assert filled.text == ""
        assert filled.note


# --- The flow


@pytest.fixture
def writer(gateway):
    """The fake gateway, also answering a paste's reading and a form's draft."""
    gateway.reading = ReadForm(questions=[])
    gateway.drafts = FormAnswers(answers=[])

    def answer(request):
        outputs = {
            Extracted: gateway.extraction,
            FitVerdict: gateway.verdict,
            ReadForm: gateway.reading,
            FormAnswers: gateway.drafts,
        }
        output = outputs[request.output]
        if isinstance(output, GatewayResult):
            return output
        return GatewayResult(CallOutcome.OK, output=output, model="writer", usage=Usage(900, 300))

    gateway.answer = answer
    return gateway


@pytest.fixture
def client(person, client_for):
    client = client_for(person)
    assert client.put("/api/cv/facts", data=FACTS, content_type=JSON).status_code == 200
    return client


@pytest.fixture
def application(person):
    with tenant_context(person.pk):
        return Application.objects.create(
            company_name="Example Corp",
            role_title="Data Analyst",
            last_activity_at=date(2026, 11, 20),
            posting_snapshot={"title": "Data Analyst", "description": TEXT},
        )


def form_url(application) -> str:
    return f"/api/applications/{application.pk}/form"


def add(client, application, label, **fields):
    response = client.post(
        f"{form_url(application)}/questions", data={"label": label, **fields}, content_type=JSON
    )
    assert response.status_code == 201, response.json()
    return next(q for q in response.json()["questions"] if q["label"] == label)


def test_the_facts_are_the_persons_and_checked_on_the_way_in(client):
    stored = client.get("/api/cv/facts").json()
    assert stored["salaries"][0]["currency"] == "CAD"
    wrong = {**FACTS, "salaries": [{"currency": "dollars", "amount": 1}]}
    assert client.put("/api/cv/facts", data=wrong, content_type=JSON).status_code == 422


def test_a_form_does_not_exist_until_the_person_adds_to_it(client, application, person):
    form = client.get(form_url(application)).json()
    assert (form["exists"], form["questions"], form["language"]) == (False, [], "en")
    with tenant_context(person.pk):
        assert not ApplicationForm.objects.exists()


PASTE = """Apply for this job
First Name *
Email *
What is your desired annual salary (CAD)? *
Type here...
What specifically at Example Corp interests you? *
Please keep it under 500 characters.
Type here...
How did you hear about Example Corp?
Start typing...
Gender
Decline to self-identify
Submit application"""


def read_question(label, **fields):
    values = {
        "hint": "",
        "field_type": "text",
        "options": [],
        "required": False,
        "max_chars": None,
        **fields,
    }
    return ReadQuestion(label=label, **values)


def test_a_paste_keeps_only_the_questions_it_holds(
    client, application, writer, django_capture_on_commit_callbacks
):
    writer.reading = ReadForm(
        questions=[
            read_question(
                "What is your desired annual salary (CAD)?", field_type="number", required=True
            ),
            read_question(
                "What specifically at Example Corp interests you?",
                hint="Please keep it under 500 characters.",
                field_type="paragraph",
                # Not in the paste: dropped, the question kept.
                options=["An invented choice"],
                max_chars=500,
                required=True,
            ),
            # Other capitals and no question mark: still the paste's words.
            read_question("How did you hear about example corp", field_type="choice"),
            read_question("Gender", field_type="choice", options=["Decline to self-identify"]),
            # Not in the paste at all: listed, never added.
            read_question("Why do you want to leave your current job?", field_type="paragraph"),
        ]
    )
    with django_capture_on_commit_callbacks(execute=True):
        started = client.post(
            f"{form_url(application)}/paste", data={"text": PASTE}, content_type=JSON
        )
    assert started.status_code == 202
    assert started.json()["job"] == "reading"
    form = client.get(form_url(application)).json()
    assert form["job"] == ""
    assert form["dropped"] == ["Why do you want to leave your current job?"]
    by_label = {question["label"]: question for question in form["questions"]}
    assert list(by_label) == [
        "What is your desired annual salary (CAD)?",
        "What specifically at Example Corp interests you?",
        "How did you hear about example corp",
        "Gender",
    ]
    salary = by_label["What is your desired annual salary (CAD)?"]
    assert (salary["topic"], salary["answer"], salary["answer_from"]) == ("salary", "90000", "fact")
    why = by_label["What specifically at Example Corp interests you?"]
    assert (why["topic"], why["options"], why["max_chars"]) == ("motivation", [], 500)
    assert why["hint"] == "Please keep it under 500 characters."
    assert by_label["How did you hear about example corp"]["topic"] == "personal"
    gender = by_label["Gender"]
    assert (gender["topic"], gender["answer"], gender["options"]) == (
        "demographic",
        "",
        ["Decline to self-identify"],
    )

    # The same form pasted again adds nothing twice.
    with django_capture_on_commit_callbacks(execute=True):
        client.post(f"{form_url(application)}/paste", data={"text": PASTE}, content_type=JSON)
    assert len(client.get(form_url(application)).json()["questions"]) == 4


def test_without_the_model_a_paste_is_kept_and_nothing_is_added(
    client, application, writer, monkeypatch, django_capture_on_commit_callbacks
):
    monkeypatch.setattr(gateway_module, "get_gateway", lambda: None)
    with django_capture_on_commit_callbacks(execute=True):
        client.post(f"{form_url(application)}/paste", data={"text": PASTE}, content_type=JSON)
    form = client.get(form_url(application)).json()
    assert (form["outcome"], form["has_paste"], form["questions"]) == ("unavailable", True, [])


def test_answers_are_filled_by_code_drafted_flagged_edited_and_kept(
    client, application, person, writer, django_capture_on_commit_callbacks
):
    salary = add(client, application, "What is your desired annual salary (CAD)?")
    assert salary["answer"] == "CAD 90,000 per year"
    why = add(client, application, "What specifically at Example Corp interests you?")
    work = add(client, application, "Tell us about your experience with dashboards.")
    heard = add(client, application, "How did you hear about Example Corp?")
    gender = add(client, application, "Gender", field_type="choice")
    writer.drafts = FormAnswers(
        answers=[
            DraftedAnswer(
                question_id=why["id"],
                text="Example Corp works in English and French, and I wrote the monthly margin "
                "report in SQL.",
                source_bullet_ids=[person.sql_id],
                only_you_know=False,
            ),
            # Supervised evidence; the draft claims the building.
            DraftedAnswer(
                question_id=work["id"],
                text="I built the Power BI dashboards that the team relied on.",
                source_bullet_ids=[person.overseen_id],
                only_you_know=False,
            ),
        ]
    )
    with django_capture_on_commit_callbacks(execute=True):
        started = client.post(f"{form_url(application)}/draft", data={}, content_type=JSON)
    assert started.status_code == 202
    assert started.json()["job"] == "drafting"
    sent = writer.requests[-1].content
    assert f"[{why['id']}] (" in sent
    assert work["label"] in sent
    # Only the drafted topics reach the writer.
    for question in (salary, heard, gender):
        assert question["label"] not in sent
    assert "We work in English and French." in sent

    form = client.get(form_url(application)).json()
    by_id = {question["id"]: question for question in form["questions"]}
    assert (by_id[why["id"]]["answer_from"], by_id[why["id"]]["flags"]) == ("writer", [])
    assert [source["id"] for source in by_id[why["id"]]["cited"]] == [person.sql_id]
    drafted = by_id[work["id"]]
    assert [flag["problems"] for flag in drafted["flags"]] == [["verb_claims_more"]]
    assert by_id[heard["id"]]["answer"] == ""
    assert by_id[gender["id"]]["answer"] == ""

    url = f"{form_url(application)}/questions/{work['id']}"
    # Flagged: kept only once the person stands by it, or fixes it.
    assert client.post(f"{url}/keep", data={}, content_type=JSON).status_code == 409
    fixed = "I supervised the contractor who built the Power BI dashboards."
    changed = client.patch(url, data={"answer": fixed}, content_type=JSON).json()
    edited = next(q for q in changed["questions"] if q["id"] == work["id"])
    assert (edited["answer_from"], edited["flags"]) == ("person", [])
    kept = client.post(f"{url}/keep", data={}, content_type=JSON)
    assert kept.status_code == 201
    assert (kept.json()["kind"], kept.json()["text"]) == ("other", fixed)
    why_kept = client.post(
        f"{form_url(application)}/questions/{why['id']}/keep", data={}, content_type=JSON
    )
    assert why_kept.json()["kind"] == "why_us"

    # Drafting again never replaces what the person wrote.
    with django_capture_on_commit_callbacks(execute=True):
        client.post(f"{form_url(application)}/draft", data={}, content_type=JSON)
    again = client.get(form_url(application)).json()
    assert next(q for q in again["questions"] if q["id"] == work["id"])["answer"] == fixed

    # And the call is shown again exactly as it was sent.
    with tenant_context(person.pk):
        call = (
            LlmCall.objects.filter(task="writer", entity_type="application_form")
            .order_by("-id")
            .first()
        )
        assert rebuild(call).status == "identical"


def test_a_question_answered_before_gets_the_kept_answer_with_no_call(
    client, application, person, writer, django_capture_on_commit_callbacks
):
    asked = "How do you use AI in your professional or personal life?"
    with tenant_context(person.pk):
        Answer.objects.create(question=asked, text="Mostly to draft SQL that I then review.")
    question = add(client, application, asked)
    assert (question["answer_from"], question["answer"]) == (
        "saved",
        "Mostly to draft SQL that I then review.",
    )
    with django_capture_on_commit_callbacks(execute=True):
        response = client.post(f"{form_url(application)}/draft", data={}, content_type=JSON)
    assert response.json()["job"] == ""
    assert not any(request.output is FormAnswers for request in writer.requests)

    # Asked for by name, it is drafted again.
    writer.drafts = FormAnswers(
        answers=[
            DraftedAnswer(
                question_id=question["id"],
                text="I use it to draft SQL, then check it myself.",
                source_bullet_ids=[person.sql_id],
                only_you_know=False,
            )
        ]
    )
    with django_capture_on_commit_callbacks(execute=True):
        client.post(
            f"{form_url(application)}/draft",
            data={"question_ids": [question["id"]], "note": "shorter"},
            content_type=JSON,
        )
    assert "shorter" in writer.requests[-1].content
    redrafted = client.get(form_url(application)).json()["questions"][0]
    assert redrafted["answer_from"] == "writer"


def test_the_writer_is_held_to_options_limits_and_what_only_the_person_knows(
    client, application, person, writer, django_capture_on_commit_callbacks
):
    choice = add(
        client,
        application,
        "Do you have experience with SQL?",
        field_type="choice",
        options=["Yes", "No"],
    )
    other = add(
        client,
        application,
        "Which reporting tool do you prefer?",
        field_type="choice",
        options=["Power BI", "Looker"],
    )
    short = add(client, application, "Describe your reporting work.", max_chars=20)
    unknown = add(client, application, "Tell us about your hobbies.")
    writer.drafts = FormAnswers(
        answers=[
            DraftedAnswer(
                question_id=choice["id"],
                text="yes.",
                source_bullet_ids=[person.sql_id],
                only_you_know=False,
            ),
            DraftedAnswer(
                question_id=other["id"], text="Tableau", source_bullet_ids=[], only_you_know=False
            ),
            DraftedAnswer(
                question_id=short["id"],
                text="I wrote the monthly margin report in SQL.",
                source_bullet_ids=[person.sql_id],
                only_you_know=False,
            ),
            DraftedAnswer(
                question_id=unknown["id"], text="", source_bullet_ids=[], only_you_know=True
            ),
        ]
    )
    with django_capture_on_commit_callbacks(execute=True):
        client.post(f"{form_url(application)}/draft", data={}, content_type=JSON)
    by_id = {q["id"]: q for q in client.get(form_url(application)).json()["questions"]}
    assert (by_id[choice["id"]]["answer"], by_id[choice["id"]]["problems"]) == ("Yes", [])
    assert "not_an_option" in by_id[other["id"]]["problems"]
    assert by_id[short["id"]]["problems"] == ["too_long"]
    assert by_id[unknown["id"]]["answer"] == ""
    assert "Only you can answer" in by_id[unknown["id"]]["note"]


def test_without_the_model_facts_are_still_filled(
    client, application, writer, monkeypatch, django_capture_on_commit_callbacks
):
    add(client, application, "What is your desired annual salary (CAD)?")
    add(client, application, "What specifically at Example Corp interests you?")
    monkeypatch.setattr(gateway_module, "get_gateway", lambda: None)
    with django_capture_on_commit_callbacks(execute=True):
        client.post(f"{form_url(application)}/draft", data={}, content_type=JSON)
    form = client.get(form_url(application)).json()
    assert form["outcome"] == "unavailable"
    assert [question["answer"] for question in form["questions"]] == ["CAD 90,000 per year", ""]


def test_self_identification_is_never_kept(client, application, person):
    gender = add(client, application, "Gender", field_type="choice")
    url = f"{form_url(application)}/questions/{gender['id']}"
    assert client.patch(url, data={"answer": "Something"}, content_type=JSON).status_code == 409
    assert client.post(f"{url}/keep", data={}, content_type=JSON).status_code == 409
    with tenant_context(person.pk):
        question = FormQuestion.objects.get(pk=gender["id"])
        question.answer = "Something"
        with pytest.raises(IntegrityError), transaction.atomic():
            question.save()

    # Moved to that topic, an answer the person wrote is dropped.
    other = add(client, application, "Tell us something about you.")
    other_url = f"{form_url(application)}/questions/{other['id']}"
    client.patch(other_url, data={"answer": "Something"}, content_type=JSON)
    moved = client.patch(other_url, data={"topic": "demographic"}, content_type=JSON).json()
    assert next(q for q in moved["questions"] if q["id"] == other["id"])["answer"] == ""


def test_an_entered_answer_is_frozen_until_unmarked(client, application):
    question = add(client, application, "When can you start?")
    url = f"{form_url(application)}/questions/{question['id']}"
    client.patch(url, data={"used": True}, content_type=JSON)
    assert client.patch(url, data={"answer": "Now"}, content_type=JSON).status_code == 409
    client.patch(url, data={"used": False}, content_type=JSON)
    assert client.patch(url, data={"answer": "Now"}, content_type=JSON).status_code == 200


def test_the_person_corrects_a_question_and_its_topic(client, application):
    question = add(client, application, "Where do you live?")
    url = f"{form_url(application)}/questions/{question['id']}"
    assert question["topic"] == "location"
    changed = client.patch(url, data={"topic": "personal"}, content_type=JSON).json()
    moved = changed["questions"][0]
    assert (moved["topic"], moved["topic_chosen"], moved["answer"]) == ("personal", True, "")
    # A topic the person chose is not sorted again when the words change.
    relabelled = client.patch(url, data={"label": "Salary?"}, content_type=JSON).json()
    assert relabelled["questions"][0]["topic"] == "personal"
    second = add(client, application, "Gender")
    order = client.patch(
        f"{form_url(application)}/questions/{second['id']}", data={"move": "up"}, content_type=JSON
    ).json()
    assert [q["id"] for q in order["questions"]] == [second["id"], question["id"]]
    assert add(client, application, "Third question")["position"] == 2
    duplicate = client.post(
        f"{form_url(application)}/questions", data={"label": "gender"}, content_type=JSON
    )
    assert duplicate.status_code == 409


def test_a_reworded_question_is_answered_again_from_the_facts(client, application):
    question = add(client, application, "Desired salary (CAD)", field_type="number")
    assert question["answer"] == "90000"
    url = f"{form_url(application)}/questions/{question['id']}"
    changed = client.patch(url, data={"label": "Desired salary (USD)"}, content_type=JSON).json()
    reworded = changed["questions"][0]
    assert reworded["answer"] == ""
    assert "never converted" in reworded["note"]
