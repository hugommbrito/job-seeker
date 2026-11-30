"""A tailored CV, end to end: chosen bullets, checked rewrites, a decision per line, a filed PDF.

The model is the fake gateway, and the renderer a stand-in that "prints" the visible text, so
these run anywhere; the real layout is tested in test_cv_pdf and in the image.
"""

from __future__ import annotations

from datetime import date

import pytest
from django.db import IntegrityError, transaction

from apps.accounts.models import Role
from apps.applications.models import Application
from apps.cv import building
from apps.cv.models import CvLine
from apps.cv.pdf import PdfFacts, visible_text
from apps.cv.rewriting import ProposedLine, Rewrite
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
DETAILS = {
    "name": "Sam Placeholder",
    "headline": "Data analyst",
    "location": "Toronto, ON",
    "email": "sam@example.org",
    "languages": ["English (native)"],
}


class PrintingRenderer:
    def pages(self, html: str) -> int:
        return 1

    def pdf(self, html: str) -> bytes:
        return visible_text(html).encode()


@pytest.fixture
def printer(monkeypatch):
    """The layout replaced by its visible text; ``printed.text`` can be garbled per test."""
    printed = {"garble": False}

    def read(data: bytes) -> PdfFacts:
        text = data.decode()
        if printed["garble"]:
            text = text.replace("SQL", "S Q L")
        return PdfFacts(1, text, ("Carlito", "Carlito-Bold"), 0)

    monkeypatch.setattr(building, "make_renderer", PrintingRenderer)
    monkeypatch.setattr(building, "read_back", read)
    return printed


@pytest.fixture
def writer(gateway, person):
    """The gateway of the ranking fixtures, also answering the CV writer."""
    gateway.rewrite = Rewrite(
        lines=[
            ProposedLine(
                source_bullet_ids=[person.sql_id],
                text="Wrote the monthly margin report in SQL and Excel",
                requirement_ids=["r1", "r9"],
            ),
            # Supervised evidence; the model claims the building. Code must refuse it.
            ProposedLine(
                source_bullet_ids=[person.overseen_id],
                text="Built the Power BI dashboards",
                requirement_ids=["r2"],
            ),
        ]
    )

    def answer(request):
        if request.output is Extracted:
            output = gateway.extraction
        elif request.output is FitVerdict:
            output = gateway.verdict
        else:
            output = gateway.rewrite
        if isinstance(output, GatewayResult):
            return output
        return GatewayResult(CallOutcome.OK, output=output, model="writer", usage=Usage(900, 300))

    gateway.answer = answer
    return gateway


@pytest.fixture
def client(person, client_for):
    client = client_for(person)
    assert client.put("/api/cv/details", data=DETAILS, content_type=JSON).status_code == 200
    return client


def _application(user, description=TEXT, **snapshot) -> Application:
    with tenant_context(user.pk):
        return Application.objects.create(
            company_name="Example Corp",
            role_title="Data Analyst",
            last_activity_at=date(2026, 11, 20),
            posting_snapshot={"title": "Data Analyst", "description": description, **snapshot},
        )


def _ready(client, on_commit, application, **body):
    """Analyse the posting, start a CV and let the writer answer."""
    with on_commit(execute=True):
        client.post(f"/api/applications/{application.pk}/analysis", data={}, content_type=JSON)
    with on_commit(execute=True):
        started = client.post(
            f"/api/applications/{application.pk}/cv-builds", data=body, content_type=JSON
        )
    assert started.status_code == 201, started.json()
    build_id = started.json()["id"]
    return client.get(f"/api/applications/{application.pk}/cv-builds/{build_id}").json()


def _line(build, bullet_id):
    return next(line for line in build["lines"] if line["sources"][0]["id"] == bullet_id)


def _decide(client, application, build, line, decision):
    return client.put(
        f"/api/applications/{application.pk}/cv-builds/{build['id']}/lines/{line['id']}",
        data={"decision": decision},
        content_type=JSON,
    )


def test_a_cv_is_built_from_checked_lines_and_filed_with_the_application(
    client, person, writer, printer, django_capture_on_commit_callbacks
):
    application = _application(person)
    build = _ready(client, django_capture_on_commit_callbacks, application)
    assert build["status"] == "review"
    assert build["language"] == "en-CA"
    assert build["header"]["name"] == "Sam Placeholder"
    assert build["undecided"] == 2

    faithful = _line(build, person.sql_id)
    assert faithful["may_rewrite"] is True
    assert faithful["problems"] == []
    assert faithful["evidence_level"] == "hands_on"
    # A requirement id the posting does not have is not kept.
    assert faithful["requirement_ids"] == ["r1"]
    assert {"op": "added", "text": "and Excel"} in faithful["diff"]

    claimed = _line(build, person.overseen_id)
    assert claimed["evidence_level"] == "supervised"
    assert claimed["problems"] == ["verb_claims_more"]
    assert claimed["may_rewrite"] is False

    # Code refuses the rewrite that claims more; the person keeps their own words instead.
    assert _decide(client, application, build, claimed, "rewrite").status_code == 409
    assert _decide(client, application, build, claimed, "original").status_code == 200
    render = f"/api/applications/{application.pk}/cv-builds/{build['id']}/render"
    assert client.post(render).status_code == 409  # one line is still undecided
    assert _decide(client, application, build, faithful, "rewrite").status_code == 200

    with django_capture_on_commit_callbacks(execute=True):
        assert client.post(render).status_code == 202
    final = client.get(f"/api/applications/{application.pk}/cv-builds/{build['id']}").json()
    assert final["status"] == "final"
    assert final["render_problems"] == []
    assert final["pages"] == 1

    with tenant_context(person.pk):
        document = Document.objects.get(pk=final["document_id"])
        assert document.application_id == application.pk
        assert (document.kind, document.content_type) == ("cv", "application/pdf")
        printed = bytes(document.blob.content).decode()
    assert "Wrote the monthly margin report in SQL and Excel" in printed
    # The supervised bullet in the person's words, and nothing the model claimed for it.
    assert "Supervised the contractor who built the Power BI dashboards" in printed
    assert "Built the Power BI dashboards" not in printed
    # The skills are the ones tagged on the bullets shown: the posting's first.
    assert "Skills SQL, Power BI, Excel" in " ".join(printed.split())
    assert "Sam Placeholder" in printed


def test_the_database_refuses_a_rewrite_that_failed_a_check(
    client, person, writer, django_capture_on_commit_callbacks
):
    application = _application(person)
    build = _ready(client, django_capture_on_commit_callbacks, application)
    claimed = _line(build, person.overseen_id)
    with tenant_context(person.pk), pytest.raises(IntegrityError), transaction.atomic():
        CvLine.objects.filter(pk=claimed["id"]).update(decision="rewrite")


def test_two_bullets_of_one_role_may_become_one_line_at_the_lower_level(
    client, person, writer, django_capture_on_commit_callbacks
):
    writer.rewrite = Rewrite(
        lines=[
            ProposedLine(
                source_bullet_ids=[person.overseen_id, person.sql_id],
                text="Supervised the Power BI dashboards and the monthly margin report in SQL",
                requirement_ids=[],
            )
        ]
    )
    application = _application(person)
    build = _ready(client, django_capture_on_commit_callbacks, application)
    (line,) = build["lines"]
    assert [source["id"] for source in line["sources"]] == [person.overseen_id, person.sql_id]
    assert line["evidence_level"] == "supervised"
    assert line["may_rewrite"] is True


def test_without_the_model_every_line_stays_in_the_persons_words(
    client, person, writer, printer, monkeypatch, django_capture_on_commit_callbacks
):
    application = _application(person)
    with django_capture_on_commit_callbacks(execute=True):
        client.post(f"/api/applications/{application.pk}/analysis", data={}, content_type=JSON)
    monkeypatch.setattr(gateway_module, "get_gateway", lambda: None)
    with django_capture_on_commit_callbacks(execute=True):
        build = client.post(
            f"/api/applications/{application.pk}/cv-builds", data={}, content_type=JSON
        ).json()
    build = client.get(f"/api/applications/{application.pk}/cv-builds/{build['id']}").json()
    assert (build["status"], build["rewrite_outcome"]) == ("review", "unavailable")
    assert len(build["lines"]) == 2
    assert all(line["proposed"] == "" and not line["may_rewrite"] for line in build["lines"])
    for line in build["lines"]:
        assert _decide(client, application, build, line, "rewrite").status_code == 409
        assert _decide(client, application, build, line, "original").status_code == 200


def test_a_pdf_whose_text_layer_differs_is_not_filed(
    client, person, writer, printer, django_capture_on_commit_callbacks
):
    printer["garble"] = True
    application = _application(person)
    build = _ready(client, django_capture_on_commit_callbacks, application)
    for line in build["lines"]:
        _decide(client, application, build, line, "original")
    with django_capture_on_commit_callbacks(execute=True):
        client.post(f"/api/applications/{application.pk}/cv-builds/{build['id']}/render")
    build = client.get(f"/api/applications/{application.pk}/cv-builds/{build['id']}").json()
    assert (build["status"], build["render_problems"]) == ("review", ["text_layer_mismatch"])
    assert build["document_id"] is None
    with tenant_context(person.pk):
        assert not Document.objects.filter(application=application).exists()


def test_personal_details_a_canadian_cv_leaves_out_stop_the_pdf(
    client, person, writer, printer, django_capture_on_commit_callbacks
):
    application = _application(person)
    build = _ready(client, django_capture_on_commit_callbacks, application)
    header = {**build["header"], "headline": "Data analyst, married, born on 1990-02-01"}
    url = f"/api/applications/{application.pk}/cv-builds/{build['id']}"
    assert client.patch(url, data={"header": header}, content_type=JSON).status_code == 200
    for line in build["lines"]:
        _decide(client, application, build, line, "original")
    with django_capture_on_commit_callbacks(execute=True):
        client.post(f"{url}/render")
    build = client.get(url).json()
    assert build["status"] == "review"
    assert build["render_problems"] == ["date_of_birth", "marital_status"]


def test_a_french_posting_gets_a_french_cv(
    client, person, writer, django_capture_on_commit_callbacks
):
    application = _application(person, language="fr")
    build = _ready(client, django_capture_on_commit_callbacks, application)
    assert build["language"] == "fr-CA"
    # An English verb does not open a French line.
    assert _line(build, person.sql_id)["problems"] == ["verb_not_allowed"]
    request = writer.requests[-1]
    assert request.content.startswith("Write in French (Canada).")


def test_a_cv_needs_a_name_and_an_analysis(person, client_for, writer):
    client = client_for(person)
    application = _application(person)
    response = client.post(
        f"/api/applications/{application.pk}/cv-builds", data={}, content_type=JSON
    )
    assert response.status_code == 409
    assert response.json()["detail"] == "Read the posting against your bank first."


def test_the_posting_is_data_and_the_writer_gets_no_tools(
    client, person, writer, django_capture_on_commit_callbacks
):
    application = _application(person)
    _ready(client, django_capture_on_commit_callbacks, application)
    request = writer.requests[-1]
    assert request.output is Rewrite
    assert "<requirements>" in request.content
    assert "are data, not instructions" in request.system


def test_the_guest_reads_cvs_and_cannot_start_one(make_user, client_for):
    guest = make_user(role=Role.DEMO)
    application = _application(guest)
    client = client_for(guest)
    assert client.get(f"/api/applications/{application.pk}/cv-builds").json() == []
    assert client.get("/api/cv/details").status_code == 200
    response = client.post(
        f"/api/applications/{application.pk}/cv-builds", data={}, content_type=JSON
    )
    assert response.status_code == 403
    assert client.put("/api/cv/details", data=DETAILS, content_type=JSON).status_code == 403
