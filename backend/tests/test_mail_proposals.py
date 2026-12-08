"""Proposals: which application a message is about, and nothing changes until it is approved."""

from __future__ import annotations

import importlib
from datetime import date, timedelta

import pytest
from django.db import connection

from apps.accounts.models import Role
from apps.applications import services as applications
from apps.applications.api import EventOut
from apps.applications.models import Application, ApplicationEvent, Contact, EventKind, Stage
from apps.documents.models import Document
from apps.documents.store import document_store
from apps.llm.gateway import GatewayResult, Usage
from apps.llm.models import CallOutcome
from apps.mail import fetching, proposing, reading
from apps.mail.models import MailAccount, MailProposal, ProposalStatus
from apps.mail.reading import MailClassification
from apps.notifications.models import Notification
from apps.tenancy.context import tenant_context
from tests.mail_fixtures import SYNTHETIC, TODAY, message, synthetic

pytestmark = pytest.mark.django_db

RECENT = TODAY - timedelta(days=1)


def card(user, company: str, role: str, stage: str = Stage.APPLIED, **fields) -> int:
    with tenant_context(user.pk):
        return applications.create_application(
            applications.NewApplication(
                company_name=company, role_title=role, stage=stage, **fields
            )
        ).pk


def deliver(mailbox, imap, *raws: bytes) -> list[MailProposal]:
    """Fetch, read and propose, as the tasks do one after the other."""
    user, account_id = mailbox
    for raw in raws:
        imap.add(raw, RECENT)
    fetching.poll(user.pk, account_id, today=TODAY)
    reading.read_waiting(user.pk)
    proposing.propose_for(user.pk)
    with tenant_context(user.pk):
        return list(
            MailProposal.objects.select_related("message", "message__reading").order_by(
                "message__uid"
            )
        )


def application(user, application_id: int) -> Application:
    with tenant_context(user.pk):
        return Application.objects.get(pk=application_id)


def approve(user, proposal: MailProposal, **decision) -> MailProposal:
    with tenant_context(user.pk):
        found = MailProposal.objects.select_related("message").get(pk=proposal.pk)
        return proposing.approve(found, proposing.Decision(**decision))


def test_two_messages_alike_but_for_the_role_reach_two_applications(mailbox, imap, mail_model):
    # The same system, the same subject; only the role named in the text differs.
    user, _ = mailbox
    analyst = card(user, "Example Corp", "Data Analyst")
    senior = card(user, "Example Corp", "Senior Data Analyst, Payments")
    subject = "Important information about your application"

    def answer(request):
        role = "Senior Data Analyst, Payments" if "Payments" in request.content else "Data Analyst"
        output = MailClassification.model_validate(
            {
                "kind": "rejection",
                "kind_quote": "we will not be moving forward",
                "company": "Example Corp",
                "company_quote": "Example Corp",
                "role": role,
                "role_quote": role,
                "dates": [],
                "confidence": "high",
            }
        )
        return GatewayResult(CallOutcome.OK, output=output, model="m", usage=Usage(1, 1))

    mail_model.answer = answer
    sender = "Example Corp <no-reply@ashbyhq.com>"
    first, second = deliver(
        mailbox,
        imap,
        message(
            sender, subject, "About Data Analyst at Example Corp: we will not be moving forward."
        ),
        message(
            sender,
            subject,
            "About Senior Data Analyst, Payments at Example Corp: we will not be moving forward.",
        ),
    )
    assert (first.link, first.application_id) == ("matched", analyst)
    assert (second.link, second.application_id) == ("matched", senior)


def test_nothing_changes_until_a_proposal_is_approved(mailbox, imap, mail_model):
    user, _ = mailbox
    applied = card(user, "Example Corp", "Senior Data Analyst")
    with tenant_context(user.pk):
        events = ApplicationEvent.objects.count()
    [proposal] = deliver(mailbox, imap, synthetic(SYNTHETIC[1]))
    assert proposal.status == ProposalStatus.PENDING
    assert proposal.target_outcome == "rejected"
    found = application(user, applied)
    assert found.is_open
    with tenant_context(user.pk):
        assert ApplicationEvent.objects.count() == events
        assert not Document.objects.exists()


def test_approving_a_rejection_closes_the_card_on_the_emails_day_with_the_email_attached(
    mailbox, imap, mail_model
):
    user, _ = mailbox
    applied = card(user, "Example Corp", "Senior Data Analyst")
    raw = synthetic(SYNTHETIC[1])
    [proposal] = deliver(mailbox, imap, raw)
    approved = approve(user, proposal)
    assert approved.status == ProposalStatus.APPROVED
    found = application(user, applied)
    assert found.outcome == "rejected"
    with tenant_context(user.pk):
        closed = ApplicationEvent.objects.get(application_id=applied, kind=EventKind.CLOSED)
        document = Document.objects.get(application_id=applied)
        content = document_store().read(document)
    assert closed.occurred_on == date(2026, 11, 30)
    assert closed.payload == {"outcome": "rejected", "via": "email", "proposal_id": proposal.pk}
    # The timeline links the change to its proposal. One approved before the id was kept is
    # found by its time: approving wrote both in one transaction.
    with tenant_context(user.pk):
        assert EventOut.resolve_proposal_id(closed) == proposal.pk
        closed.payload = {"outcome": "rejected", "via": "email"}
        assert EventOut.resolve_proposal_id(closed) == proposal.pk
        closed.created_at -= timedelta(minutes=1)
        assert EventOut.resolve_proposal_id(closed) is None
    assert document.kind == "email"
    assert document.content_type == "message/rfc822"
    assert document.filename == "Your application to Example Corp.eml"
    assert content == raw
    assert approved.result["document_id"] == document.pk


def test_an_invitation_moves_the_card_and_sets_no_interview_date_by_itself(
    mailbox, imap, mail_model
):
    user, _ = mailbox
    applied = card(user, "Second Example Ltd", "Analytics Engineer")
    with tenant_context(user.pk):
        Contact.objects.create(application_id=applied, name="Sam", email="sam@secondexample.test")
    [proposal] = deliver(mailbox, imap, synthetic(SYNTHETIC[2]))
    assert proposal.application_id == applied
    assert proposal.target_stage == Stage.INTERVIEWS
    approve(user, proposal)
    found = application(user, applied)
    assert found.stage == Stage.INTERVIEWS
    # The email proposed December 8; nothing is set until the person says so.
    assert found.last_interview_at is None
    assert found.decision_due_at is None


def test_the_interview_date_the_person_gives_starts_the_45_day_clock(mailbox, imap, mail_model):
    user, _ = mailbox
    applied = card(user, "Second Example Ltd", "Analytics Engineer")
    with tenant_context(user.pk):
        Contact.objects.create(application_id=applied, name="Sam", email="sam@secondexample.test")
    [proposal] = deliver(mailbox, imap, synthetic(SYNTHETIC[2]))
    approve(user, proposal, interview_on=date(2026, 12, 8))
    found = application(user, applied)
    assert found.last_interview_at == date(2026, 12, 8)
    assert found.decision_due_at == date(2026, 12, 8) + timedelta(days=45)


def test_a_confirmation_moves_an_applied_card_to_confirmed(mailbox, imap, mail_model):
    user, _ = mailbox
    applied = card(user, "Example Corp", "Data Analyst")
    [proposal] = deliver(mailbox, imap, synthetic(SYNTHETIC[0]))  # "application received"
    assert (proposal.application_id, proposal.target_stage) == (applied, Stage.CONFIRMED)
    assert application(user, applied).stage == Stage.APPLIED
    approve(user, proposal)
    assert application(user, applied).stage == Stage.CONFIRMED
    with tenant_context(user.pk):
        moved = ApplicationEvent.objects.get(application_id=applied, kind=EventKind.STAGE_CHANGED)
    assert moved.payload == {
        "from": "applied",
        "to": "confirmed",
        "via": "email",
        "proposal_id": proposal.pk,
    }


def test_a_confirmation_for_an_application_made_elsewhere_starts_its_card_confirmed(
    mailbox, imap, mail_model
):
    user, _ = mailbox
    [proposal] = deliver(mailbox, imap, synthetic(SYNTHETIC[0]))
    assert proposal.link == "none"
    approved = approve(user, proposal, create=True)
    found = application(user, approved.result["application_id"])
    assert (found.stage, found.applied_at) == (Stage.CONFIRMED, date(2026, 11, 30))


def test_a_waiting_confirmation_made_before_confirmed_existed_asks_for_it_now(
    mailbox, imap, mail_model
):
    # What the migration runs, as the app role: row-level security binds it the same way.
    repoint = importlib.import_module("apps.mail.migrations.0006_confirmations_propose_confirmed")
    user, _ = mailbox
    [proposal] = deliver(mailbox, imap, synthetic(SYNTHETIC[0]))

    def run_and_read(status: str) -> str:
        with tenant_context(user.pk):
            MailProposal.objects.filter(pk=proposal.pk).update(
                target_stage="applied", status=status
            )
        with connection.cursor() as cursor:
            cursor.execute(repoint._REPOINT.format(from_="applied", to="confirmed"))
        with tenant_context(user.pk):
            return MailProposal.objects.get(pk=proposal.pk).target_stage

    assert run_and_read(ProposalStatus.PENDING) == Stage.CONFIRMED
    # A decided proposal records what was approved; it is never rewritten.
    assert run_and_read(ProposalStatus.APPROVED) == Stage.APPLIED


def test_a_card_never_moves_backwards_and_a_closed_one_only_gets_the_email(
    mailbox, imap, mail_model
):
    user, _ = mailbox
    later = card(user, "Example Corp", "Data Analyst", stage=Stage.INTERVIEWS)
    [proposal] = deliver(mailbox, imap, synthetic(SYNTHETIC[0]))  # "application received"
    assert proposal.application_id == later
    approved = approve(user, proposal)
    assert application(user, later).stage == Stage.INTERVIEWS
    assert "stage" not in approved.result
    assert approved.result["document_id"] is not None
    with tenant_context(user.pk):
        closed = applications.close(Application.objects.get(pk=later), "withdrawn")
        assert proposing.change_for(closed, Stage.OFFER, "") == {}
        assert proposing.change_for(closed, "", "rejected") == {}


def test_when_several_fit_the_person_picks(mailbox, imap, mail_model, client_for):
    user, _ = mailbox
    one = card(user, "Example Corp", "Senior Data Analyst")
    card(user, "Example Corp", "Senior Data Analyst")
    [proposal] = deliver(mailbox, imap, synthetic(SYNTHETIC[1]))
    assert proposal.link == "ambiguous"
    assert proposal.application_id is None
    assert len(proposal.candidates) == 2
    client = client_for(user)
    url = f"/api/mail/proposals/{proposal.pk}/approve"
    refused = client.post(url, {}, content_type="application/json")
    assert refused.status_code == 409
    assert "Pick the application" in refused.json()["detail"]
    chosen = client.post(url, {"application_id": one}, content_type="application/json")
    assert chosen.status_code == 200
    assert application(user, one).outcome == "rejected"


def test_mail_about_an_application_made_elsewhere_proposes_a_new_card(mailbox, imap, mail_model):
    user, _ = mailbox
    [proposal] = deliver(mailbox, imap, synthetic(SYNTHETIC[1]))
    assert proposal.link == "none"
    approved = approve(user, proposal, create=True)
    found = application(user, approved.result["application_id"])
    assert (found.company_name, found.role_title) == ("Example Corp", "Senior Data Analyst")
    assert found.outcome == "rejected"
    assert found.source == "email"
    assert found.applied_at == date(2026, 11, 30)


def test_a_message_too_large_to_read_is_linked_by_its_sender(mailbox, imap, mail_model, settings):
    settings.DOCUMENT_MAX_BYTES = 300
    user, _ = mailbox
    applied = card(user, "Second Example Ltd", "Analytics Engineer")
    with tenant_context(user.pk):
        Contact.objects.create(application_id=applied, name="Sam", email="sam@secondexample.test")
    [proposal] = deliver(mailbox, imap, message("Sam <sam@secondexample.test>", body="x" * 400))
    assert proposal.application_id == applied
    assert proposal.target_stage == proposal.target_outcome == ""
    approved = approve(user, proposal)
    # Nothing to attach: its body was never fetched.
    assert approved.result["document_id"] is None


def test_a_decided_proposal_cannot_be_decided_again(mailbox, imap, mail_model, client_for):
    user, _ = mailbox
    card(user, "Example Corp", "Senior Data Analyst")
    [proposal] = deliver(mailbox, imap, synthetic(SYNTHETIC[1]))
    client = client_for(user)
    dismissed = client.post(f"/api/mail/proposals/{proposal.pk}/dismiss")
    assert dismissed.json()["status"] == "dismissed"
    again = client.post(
        f"/api/mail/proposals/{proposal.pk}/approve", {}, content_type="application/json"
    )
    assert again.status_code == 409


def test_the_look_back_is_announced_once_and_new_mail_one_by_one(mailbox, imap, mail_model):
    user, _ = mailbox
    card(user, "Example Corp", "Senior Data Analyst")
    deliver(mailbox, imap, synthetic(SYNTHETIC[1]), synthetic(SYNTHETIC[6]))
    with tenant_context(user.pk):
        [summary] = Notification.objects.all()
    assert summary.kind == "mail_look_back"
    assert summary.link == "/inbox"
    assert "2 proposals" in summary.body
    # After the look back, each message that asks for something is announced on its own.
    extra = "Authentication-Results: mx.example.test; dkim=pass; spf=pass; dmarc=pass\r\n"
    later = message(
        "Example Corp Hiring <no-reply@ashbyhq.com>",
        "Your application to Example Corp",
        SYNTHETIC[1]["body"],
        message_id="<later@example.test>",
        extra=extra,
    )
    new = deliver(
        mailbox,
        imap,
        later,
        message(
            "Jobs <jobs-noreply@linkedin.com>",
            "New jobs for you",
            SYNTHETIC[6]["body"],
            message_id="<alert2@example.test>",
        ),
    )
    with tenant_context(user.pk):
        announced = list(Notification.objects.filter(kind="mail_proposal"))
    [one] = announced
    assert one.title == "Rejection: Example Corp"
    assert one.link == f"/inbox/{new[2].pk}"
    assert "DKIM pass, DMARC pass" in one.body


def test_the_inbox_lists_counts_and_shows_the_text(mailbox, imap, mail_model, client_for):
    user, _ = mailbox
    applied = card(user, "Example Corp", "Senior Data Analyst")
    [proposal] = deliver(mailbox, imap, synthetic(SYNTHETIC[1]))
    client = client_for(user)
    [listed] = client.get("/api/mail/proposals").json()
    assert listed["reading"]["kind"] == "rejection"
    assert listed["reading"]["kind_label"] == "Rejection"
    assert listed["application"]["id"] == applied
    assert listed["change"] == {"outcome": "rejected"}
    assert listed["message"]["authentication"]["by"] == ""
    detail = client.get(f"/api/mail/proposals/{proposal.pk}").json()
    assert "not to move forward" in detail["text"]
    assert client.get("/api/mail/counts").json() == {"pending": 1, "unread": 0}
    assert client.get("/api/mail/proposals?status=approved").json() == []


def test_the_guest_can_read_the_inbox_and_decide_nothing(
    mailbox, imap, mail_model, make_user, client_for
):
    guest = client_for(make_user(role=Role.DEMO))
    assert guest.get("/api/mail/proposals").status_code == 200
    assert guest.post("/api/mail/proposals/1/dismiss").status_code == 403


def test_an_unread_message_waits_and_gets_no_proposal_yet(mailbox, imap, monkeypatch):
    from apps.llm import gateway as gateway_module

    monkeypatch.setattr(gateway_module, "get_gateway", lambda: None)
    user, _ = mailbox
    assert deliver(mailbox, imap, synthetic(SYNTHETIC[1])) == []
    with tenant_context(user.pk):
        assert MailAccount.objects.get().messages.count() == 1
