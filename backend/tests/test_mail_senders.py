"""The opt-in header pass: senders that seem to be about jobs, read only once approved."""

from __future__ import annotations

from datetime import timedelta

import pytest

from apps.mail import fetching
from apps.mail.models import MailAccount, MailMessage, MailSender
from apps.mail.suggesting import related, value_for
from apps.tenancy.context import tenant_context
from tests.mail_fixtures import TODAY, message

pytestmark = pytest.mark.django_db

RECENT = TODAY - timedelta(days=1)


def opt_in(user) -> None:
    with tenant_context(user.pk):
        MailAccount.objects.update(suggest_senders=True)


def senders(user) -> dict[str, MailSender]:
    with tenant_context(user.pk):
        return {sender.value: sender for sender in MailSender.objects.all()}


def test_the_rules_look_at_the_subject_and_the_senders_name_only():
    assert related("noreply@company.test", "", "Your application to Analyst")
    assert related("noreply@company.test", "", "Invitation: entrevue pour le poste")
    assert related("careers@company.test", "", "Hello")
    assert related("noreply@company.test", "Company Talent Team", "Hello")
    assert not related("friend@company.test", "A friend", "Dinner on Friday?")
    assert not related("chris@company.test", "Chris", "Shared a photo")


def test_a_free_mail_sender_is_suggested_as_one_address():
    assert value_for("Recruiter.Person@Gmail.com") == "recruiter.person@gmail.com"
    assert value_for("talent@jobs.company.test") == "jobs.company.test"


def test_nothing_is_looked_at_without_the_persons_yes(mailbox, imap):
    user, account_id = mailbox
    imap.add(message("Careers <careers@unknown.test>", "Your application"), RECENT)
    fetching.poll(user.pk, account_id, today=TODAY)
    assert senders(user) == {}
    assert not [c for c in imap.commands if c[0] == "SEARCH" and len(c) == 3]


def test_the_header_pass_suggests_and_fetches_no_body(mailbox, imap):
    user, account_id = mailbox
    opt_in(user)
    imap.add(message("Careers <careers@unknown.test>", "Your application to Analyst"), RECENT)
    imap.add(message("Careers <careers@unknown.test>", "Next steps"), RECENT)
    imap.add(message("A friend <friend@example.org>", "Dinner"), RECENT)
    imap.add(message("Myself <other@example.test>", "Your application"), RECENT)
    imap.add(message("no-reply@ashbyhq.com", "Your application"), RECENT)
    counts = fetching.poll(user.pk, account_id, today=TODAY)
    found = senders(user)
    assert set(found) == {"unknown.test"}
    assert found["unknown.test"].status == "suggested"
    assert found["unknown.test"].matched == 2
    assert found["unknown.test"].subjects == ["Your application to Analyst", "Next steps"]
    assert counts["suggested"] == 1
    # Its mail is not read until approved: only the shipped sender's message was stored.
    with tenant_context(user.pk):
        assert list(MailMessage.objects.values_list("admitted_by", flat=True)) == ["ashbyhq.com"]
    fetched = [c for c in imap.commands if c[0] == "FETCH"]
    assert all("HEADER.FIELDS" in c[2] for c in fetched if "BODY.PEEK[]" not in c[2])
    bodies = [c for c in fetched if "BODY.PEEK[]" in c[2]]
    assert len(bodies) == 1
    assert imap.seen == set()


def test_a_second_pass_looks_only_at_new_messages(mailbox, imap):
    user, account_id = mailbox
    opt_in(user)
    imap.add(message("Careers <careers@unknown.test>", "Your application"), RECENT)
    fetching.poll(user.pk, account_id, today=TODAY)
    imap.commands.clear()
    fetching.poll(user.pk, account_id, today=TODAY)
    headers = [c for c in imap.commands if c[0] == "FETCH" and "SUBJECT)" in c[2]]
    assert headers == []
    assert senders(user)["unknown.test"].matched == 1


def test_an_approved_sender_is_read_back_ninety_days_and_a_declined_one_never_again(
    mailbox, imap, client_for
):
    user, account_id = mailbox
    opt_in(user)
    imap.add(message("Careers <careers@unknown.test>", "Your application"), RECENT)
    imap.add(message("Talent <talent@other.test>", "Interview"), RECENT)
    fetching.poll(user.pk, account_id, today=TODAY)
    client = client_for(user)
    listed = {sender["value"]: sender for sender in client.get("/api/mail/senders").json()}
    approve = client.patch(
        f"/api/mail/senders/{listed['unknown.test']['id']}",
        {"status": "approved"},
        content_type="application/json",
    )
    assert approve.json()["status"] == "approved"
    client.patch(
        f"/api/mail/senders/{listed['other.test']['id']}",
        {"status": "declined"},
        content_type="application/json",
    )
    imap.add(message("Talent <talent@other.test>", "Another interview"), RECENT)
    fetching.poll(user.pk, account_id, today=TODAY)
    with tenant_context(user.pk):
        stored = list(MailMessage.objects.values_list("admitted_by", "admitted_because"))
    assert stored == [("unknown.test", "approved")]
    assert senders(user)["other.test"].status == "declined"
    assert senders(user)["other.test"].matched == 1


def test_a_sender_can_be_added_by_hand(mailbox, imap, client_for):
    user, account_id = mailbox
    client = client_for(user)
    added = client.post(
        "/api/mail/senders",
        {"value": "https://www.byhand.test/careers"},
        content_type="application/json",
    )
    assert added.status_code == 201
    assert added.json()["value"] == "byhand.test"
    assert added.json()["added_by_hand"] is True
    imap.add(message("Recruiter <recruiter@byhand.test>", "Hello"), RECENT)
    fetching.poll(user.pk, account_id, today=TODAY)
    with tenant_context(user.pk):
        assert MailMessage.objects.get().admitted_because == "approved"


@pytest.mark.parametrize(
    ("value", "status"),
    [("gmail.com", 422), ("not a domain", 422), ("someone@gmail.com", 201), ("a@", 422)],
)
def test_a_sender_added_by_hand_must_be_a_domain_or_an_address(mailbox, client_for, value, status):
    user, _ = mailbox
    response = client_for(user).post(
        "/api/mail/senders", {"value": value}, content_type="application/json"
    )
    assert response.status_code == status
