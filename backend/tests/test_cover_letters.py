"""Cover letters: a model draft held to its sources sentence by sentence, edited and filed."""

from __future__ import annotations

from datetime import date

import pytest

from apps.applications.models import Application
from apps.cv import building, pdf
from apps.cv.claims import Source, check_prose
from apps.cv.letters import Letter, Paragraph, long_date
from apps.cv.models import Answer, AnswerKind
from apps.cv.pdf import PdfFacts, visible_text
from apps.documents.models import Document
from apps.llm import gateway as gateway_module
from apps.llm.gateway import GatewayResult, Usage
from apps.llm.models import CallOutcome
from apps.ranking.extraction import Extracted
from apps.ranking.judging import FitVerdict
from apps.tenancy.context import tenant_context
from tests.ranking_fixtures import TEXT

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("no_waiting")]

JSON = "application/json"
DETAILS = {"name": "Sam Placeholder", "location": "Toronto, ON", "email": "sam@example.org"}

SUPERVISED = Source(
    2,
    role_id=0,
    text="Supervised the contractor who built the Power BI dashboards",
    evidence_level="supervised",
    skills=("Power BI",),
    role_words="Analyst Example Retail Ltd",
)


# --- Prose checks


def test_a_sentence_claiming_more_than_its_source_is_flagged():
    flags = check_prose(
        "I supervised the Power BI dashboards. I built them myself in 2022.",
        [SUPERVISED],
        language="en-CA",
        vocabulary=["Power BI"],
        level="supervised",
    )
    assert [(flag.sentence, flag.problems) for flag in flags] == [
        ("I built them myself in 2022.", ("number_not_in_sources", "verb_claims_more"))
    ]


def test_a_verb_the_source_uses_for_someone_else_is_flagged_only_with_the_person_as_subject():
    flags = check_prose(
        "I supervised the contractor who built the Power BI dashboards. I built them too.",
        [SUPERVISED],
        language="en-CA",
        vocabulary=["Power BI"],
        level="supervised",
    )
    assert [(flag.sentence, flag.problems) for flag in flags] == [
        ("I built them too.", ("verb_claims_more",))
    ]


def test_words_a_slash_joins_in_a_letter_are_read_as_if_written_apart():
    # ADR 0065: a pair stands when its sources give each name, and a verb in a pair is a verb.
    web = Source(
        5,
        role_id=0,
        text="Developed the checkout pages for the online store",
        evidence_level="hands_on",
        skills=("JavaScript", "TypeScript"),
        role_words="Developer Example Retail Ltd",
    )
    flags = check_prose(
        "I developed its checkout pages in JavaScript/TypeScript. I also know Python/TypeScript.",
        [web],
        language="en-CA",
        vocabulary=["JavaScript/TypeScript", "Python"],
        level="hands_on",
    )
    assert [(flag.sentence, flag.problems) for flag in flags] == [
        ("I also know Python/TypeScript.", ("name_not_in_sources", "skill_not_on_sources"))
    ]
    flags = check_prose(
        "I supervised the contractor who built the Power BI dashboards. I tested/built them too.",
        [SUPERVISED],
        language="en-CA",
        vocabulary=["Power BI"],
        level="supervised",
    )
    assert [(flag.sentence, flag.problems) for flag in flags] == [
        ("I tested/built them too.", ("verb_claims_more",))
    ]


def test_the_company_the_role_and_the_persons_own_answers_may_be_named():
    flags = check_prose(
        "I would like to join Example Corp as its Data Analyst, because its tools help "
        "Toronto's small shops.",
        [SUPERVISED],
        language="en-CA",
        vocabulary=["Power BI"],
        context="Example Corp Data Analyst its tools help Toronto's small shops",
    )
    assert flags == []


def test_a_skill_only_the_posting_names_is_flagged():
    flags = check_prose(
        "I have used Looker for reporting.",
        [SUPERVISED],
        language="en-CA",
        vocabulary=["Power BI", "Looker"],
        context="Example Corp asks for Looker",
    )
    assert [flag.problems for flag in flags] == [("skill_not_on_sources",)]


def test_dates_are_written_in_the_letters_language():
    assert long_date(date(2026, 11, 30), "en-CA") == "November 30, 2026"
    assert long_date(date(2026, 8, 1), "fr-CA") == "1 août 2026"


# --- The flow


class PrintingRenderer:
    def pages(self, html: str) -> int:
        return 1

    def pdf(self, html: str) -> bytes:
        return visible_text(html).encode()


@pytest.fixture
def printer(monkeypatch):
    monkeypatch.setattr(building, "make_renderer", PrintingRenderer)
    monkeypatch.setattr(
        building, "read_back", lambda data: PdfFacts(1, data.decode(), ("Carlito",), 0)
    )


@pytest.fixture
def writer(gateway, person):
    gateway.letter = Letter(
        paragraphs=[
            Paragraph(
                text="I would like to join Example Corp as its Data Analyst.",
                source_bullet_ids=[],
            ),
            Paragraph(
                text="I wrote the monthly margin report in SQL and Excel.",
                source_bullet_ids=[person.sql_id],
            ),
            # Supervised evidence; the draft claims the building.
            Paragraph(
                text="I built the Power BI dashboards that the team relied on.",
                source_bullet_ids=[person.overseen_id],
            ),
        ]
    )

    def answer(request):
        if request.output is Extracted:
            output = gateway.extraction
        elif request.output is FitVerdict:
            output = gateway.verdict
        else:
            output = gateway.letter
        if isinstance(output, GatewayResult):
            return output
        return GatewayResult(CallOutcome.OK, output=output, model="writer", usage=Usage(900, 300))

    gateway.answer = answer
    return gateway


@pytest.fixture
def client(person, client_for):
    client = client_for(person)
    client.put("/api/cv/details", data=DETAILS, content_type=JSON)
    return client


def _application(user) -> Application:
    with tenant_context(user.pk):
        return Application.objects.create(
            company_name="Example Corp",
            role_title="Data Analyst",
            last_activity_at=date(2026, 11, 20),
            posting_snapshot={"title": "Data Analyst", "description": TEXT},
        )


def _drafted(client, on_commit, application):
    with on_commit(execute=True):
        client.post(f"/api/applications/{application.pk}/analysis", data={}, content_type=JSON)
    with on_commit(execute=True):
        started = client.post(
            f"/api/applications/{application.pk}/cover-letters", data={}, content_type=JSON
        )
    assert started.status_code == 201, started.json()
    return client.get(
        f"/api/applications/{application.pk}/cover-letters/{started.json()['id']}"
    ).json()


def test_a_letter_is_drafted_flagged_edited_and_filed(
    client, person, writer, printer, django_capture_on_commit_callbacks
):
    with tenant_context(person.pk):
        Answer.objects.create(kind=AnswerKind.WHY_US, text="Its tools help small shops.")
    application = _application(person)
    letter = _drafted(client, django_capture_on_commit_callbacks, application)
    assert letter["status"] == "review"
    assert letter["body"].startswith("I would like to join Example Corp as its Data Analyst.")
    assert [flag["problems"] for flag in letter["flags"]] == [["verb_claims_more"]]
    assert "Its tools help small shops." in writer.requests[-1].content

    url = f"/api/applications/{application.pk}/cover-letters/{letter['id']}"
    # Flagged: the PDF waits for the person to read and stand by what is flagged.
    assert client.post(f"{url}/render", data={}, content_type=JSON).status_code == 409

    edited = letter["body"].replace(
        "I built the Power BI dashboards that the team relied on.",
        "I supervised the contractor who built the Power BI dashboards.",
    )
    changed = client.patch(url, data={"body": edited}, content_type=JSON).json()
    assert changed["flags"] == []

    with django_capture_on_commit_callbacks(execute=True):
        assert client.post(f"{url}/render", data={}, content_type=JSON).status_code == 202
    final = client.get(url).json()
    assert final["status"] == "final", final["render_problems"]
    with tenant_context(person.pk):
        document = Document.objects.get(pk=final["document_id"])
        printed = bytes(document.blob.content).decode()
    assert document.kind == "cover_letter"
    assert "Dear hiring team," in printed
    assert "I supervised the contractor who built the Power BI dashboards." in printed
    assert "Sam Placeholder" in printed


def test_an_acknowledged_flag_lets_the_person_send_their_own_words(
    client, person, writer, printer, django_capture_on_commit_callbacks
):
    application = _application(person)
    letter = _drafted(client, django_capture_on_commit_callbacks, application)
    url = f"/api/applications/{application.pk}/cover-letters/{letter['id']}"
    with django_capture_on_commit_callbacks(execute=True):
        response = client.post(f"{url}/render", data={"acknowledged": True}, content_type=JSON)
    assert response.status_code == 202
    assert client.get(url).json()["status"] == "final"


def test_without_the_model_the_person_writes_the_letter(
    client, person, writer, monkeypatch, django_capture_on_commit_callbacks
):
    application = _application(person)
    with django_capture_on_commit_callbacks(execute=True):
        client.post(f"/api/applications/{application.pk}/analysis", data={}, content_type=JSON)
    monkeypatch.setattr(gateway_module, "get_gateway", lambda: None)
    with django_capture_on_commit_callbacks(execute=True):
        letter = client.post(
            f"/api/applications/{application.pk}/cover-letters", data={}, content_type=JSON
        ).json()
    letter = client.get(f"/api/applications/{application.pk}/cover-letters/{letter['id']}").json()
    assert (letter["status"], letter["outcome"], letter["body"]) == ("review", "unavailable", "")
    url = f"/api/applications/{application.pk}/cover-letters/{letter['id']}"
    assert client.post(f"{url}/render", data={}, content_type=JSON).status_code == 409


@pytest.mark.skipif(
    not pdf.available(), reason="WeasyPrint's libraries (Pango) are not installed here"
)
def test_a_real_letter_is_one_page_with_a_matching_text_layer(
    client, person, writer, django_capture_on_commit_callbacks
):
    application = _application(person)
    letter = _drafted(client, django_capture_on_commit_callbacks, application)
    url = f"/api/applications/{application.pk}/cover-letters/{letter['id']}"
    with django_capture_on_commit_callbacks(execute=True):
        client.post(f"{url}/render", data={"acknowledged": True}, content_type=JSON)
    final = client.get(url).json()
    assert final["status"] == "final", final["render_problems"]
    assert final["pages"] == 1


def test_a_letter_needs_an_analysis(client, person, writer):
    application = _application(person)
    response = client.post(
        f"/api/applications/{application.pk}/cover-letters", data={}, content_type=JSON
    )
    assert response.status_code == 409
