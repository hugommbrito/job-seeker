"""Fetching: only the senders on the list, nothing marked as read, each message stored once."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from django.utils import timezone

from apps.accounts.models import Role
from apps.applications.models import Application, Contact
from apps.companies.models import Company
from apps.mail import fetching, parsing
from apps.mail.models import FetchOutcome, MailAccount, MailMessage, MailMessageBlob
from apps.mail.senders import Sender, admitting, domain_of, for_person
from apps.mail.tasks import poll_mailboxes
from apps.operations.models import TaskRun
from apps.profiles.models import Watch
from apps.tenancy.context import tenant_context
from tests.mail_fixtures import ADDRESS, PASSWORD, TODAY, message

pytestmark = pytest.mark.django_db

RECENT = TODAY - timedelta(days=1)


def stored(user) -> list[MailMessage]:
    with tenant_context(user.pk):
        return list(MailMessage.objects.order_by("uid"))


def account_of(user) -> MailAccount:
    with tenant_context(user.pk):
        return MailAccount.objects.get()


# --- The sender list


def test_a_domain_admits_its_subdomains_and_nothing_that_only_ends_like_it():
    sender = Sender("example.com", "watchlist")
    assert sender.admits("Jobs@Example.com")
    assert sender.admits("no-reply@talent.example.com")
    assert not sender.admits("someone@notexample.com")
    assert not sender.admits("someone@example.com.evil.test")
    exact = Sender("jobs-noreply@linkedin.com", "job_board")
    assert exact.admits("jobs-noreply@linkedin.com")
    assert not exact.admits("news@linkedin.com")


def test_a_domain_is_read_from_an_address_a_site_or_a_bare_name():
    assert domain_of("https://www.example.com/careers") == "example.com"
    assert domain_of("careers.example.com") == "careers.example.com"
    assert domain_of("Recruiter@Example.com") == "example.com"
    assert domain_of("not a domain") == ""
    assert domain_of("localhost") == ""


def test_the_list_is_the_shipped_systems_and_the_companies_applied_to_and_followed(make_user):
    user = make_user()
    followed = Company.objects.create(name="Followed Example Inc", site="https://followed.test/")
    Company.objects.create(
        name="Applied Example Corp", email_domains=["talent.applied.test", "applied.test"]
    )
    with tenant_context(user.pk):
        Watch.objects.create(company=followed)
        application = Application.objects.create(
            company_name="Applied Example", role_title="Analyst", last_activity_at=TODAY
        )
        Contact.objects.create(application=application, name="A", email="a.person@agency.test")
        Contact.objects.create(application=application, name="B", email="b.person@gmail.com")
        senders = {sender.value: sender.reason for sender in for_person()}
    assert senders["ashbyhq.com"] == "ats"
    assert senders["calendly.com"] == "scheduling"
    assert senders["jobs-noreply@linkedin.com"] == "job_board"
    assert senders["followed.test"] == "watchlist"
    assert senders["applied.test"] == senders["talent.applied.test"] == "application"
    assert senders["agency.test"] == "application"
    # A free mail provider lets in one address, never everyone on it.
    assert senders["b.person@gmail.com"] == "application"
    assert "gmail.com" not in senders
    assert "linkedin.com" not in senders


def test_another_persons_companies_are_not_on_my_list(make_user):
    me, other = make_user(), make_user()
    theirs = Company.objects.create(name="Theirs Example", site="https://theirs.test")
    with tenant_context(other.pk):
        Watch.objects.create(company=theirs)
    with tenant_context(me.pk):
        assert admitting(for_person(), "jobs@theirs.test") is None


# --- Reading a message


def test_the_plain_text_part_is_kept_and_html_alone_is_reduced_to_text():
    both = (
        b"From: Hiring <no-reply@ashbyhq.com>\r\nSubject: Update\r\nMessage-ID: <a@x.test>\r\n"
        b"MIME-Version: 1.0\r\nContent-Type: multipart/alternative; boundary=b\r\n\r\n"
        b"--b\r\nContent-Type: text/plain\r\n\r\nPlain words.\r\n"
        b"--b\r\nContent-Type: text/html\r\n\r\n<p>HTML words</p>\r\n--b--\r\n"
    )
    assert parsing.parse(both).text == "Plain words."
    html = (
        b"From: no-reply@ashbyhq.com\r\nSubject: Update\r\nMessage-ID: <b@x.test>\r\n"
        b"Content-Type: text/html; charset=utf-8\r\n\r\n"
        b"<html><style>p{}</style><script>alert(1)</script><p>We&#39;d like to talk.</p>"
        b'<img src="https://tracker.test/pixel.gif"></html>\r\n'
    )
    text = parsing.parse(html).text
    assert text == "We'd like to talk."


def test_only_the_topmost_authentication_result_counts():
    raw = (
        b"Authentication-Results: mx.google.com; dkim=pass header.i=@ashbyhq.com; "
        b"spf=pass smtp.mailfrom=ashbyhq.com; dmarc=pass (p=REJECT) header.from=ashbyhq.com\r\n"
        b"Authentication-Results: forged.test; dkim=fail; dmarc=fail\r\n"
        + message("no-reply@ashbyhq.com")
    )
    parsed = parsing.parse(raw)
    assert parsed.authentication.as_json() == {
        "by": "mx.google.com",
        "dkim": "pass",
        "spf": "pass",
        "dmarc": "pass",
    }
    assert parsing.parse(message("no-reply@ashbyhq.com")).authentication.as_json()["by"] == ""


def test_a_message_without_a_message_id_still_has_one_key():
    raw = (
        b"From: no-reply@ashbyhq.com\r\nSubject: Hello\r\n"
        b"Date: Mon, 30 Nov 2026 10:00:00 +0000\r\n\r\nBody\r\n"
    )
    assert parsing.parse(raw).key.startswith("sha256:")
    assert parsing.parse(raw).key == parsing.parse(raw).key


# --- Polling


def test_only_listed_senders_of_the_last_ninety_days_are_stored_and_nothing_is_marked_read(
    mailbox, imap
):
    user, account_id = mailbox
    wanted = imap.add(message("Hiring <no-reply@ashbyhq.com>"), RECENT)
    imap.add(message("A friend <friend@example.org>"), RECENT)
    imap.add(message("Lookalike <jobs@notashbyhq.com>"), RECENT)
    imap.add(message("Old <no-reply@ashbyhq.com>", subject="Old"), TODAY - timedelta(days=91))
    counts = fetching.poll(user.pk, account_id, today=TODAY)
    assert counts["stored"] == 1
    assert counts["passed_over"] == 1  # the lookalike: found by the server, refused here
    [kept] = stored(user)
    assert kept.uid == wanted
    assert kept.admitted_by == "ashbyhq.com"
    assert kept.admitted_because == "ats"
    assert kept.from_name == "Hiring"
    assert kept.text == "Thank you for applying."
    with tenant_context(user.pk):
        assert (
            bytes(MailMessageBlob.objects.get(message=kept).raw)
            == imap.folders["INBOX"].messages[0].raw
        )
    assert imap.seen == set()
    assert all(imap.selected_readonly)
    account = account_of(user)
    assert account.backfill_done_at is not None
    assert account.status == "connected"


def test_a_second_run_stores_nothing_again_and_does_not_look_twice_at_what_it_left(mailbox, imap):
    user, account_id = mailbox
    imap.add(message("no-reply@ashbyhq.com"), RECENT)
    imap.add(message("jobs@notashbyhq.com"), RECENT)
    fetching.poll(user.pk, account_id, today=TODAY)
    imap.commands.clear()
    counts = fetching.poll(user.pk, account_id, today=TODAY)
    assert counts["stored"] == counts["passed_over"] == 0
    assert len(stored(user)) == 1
    # It searched, and fetched nothing: neither headers nor bodies.
    assert "SEARCH" in {command[0] for command in imap.commands}
    assert "FETCH" not in {command[0] for command in imap.commands}


def test_the_same_message_in_two_folders_is_stored_once(mailbox, imap):
    user, account_id = mailbox
    with tenant_context(user.pk):
        MailAccount.objects.filter(pk=account_id).update(folders=["INBOX", "Jobs"])
    raw = message("no-reply@ashbyhq.com", message_id="<same@example.test>")
    imap.add(raw, RECENT)
    imap.add(raw, RECENT, folder="Jobs")
    counts = fetching.poll(user.pk, account_id, today=TODAY)
    assert counts["stored"] == 1
    assert counts["already_had"] == 1
    assert len(stored(user)) == 1


def test_a_new_uidvalidity_does_not_store_anything_twice(mailbox, imap):
    user, account_id = mailbox
    imap.add(message("no-reply@ashbyhq.com"), RECENT)
    fetching.poll(user.pk, account_id, today=TODAY)
    imap.folders["INBOX"].uidvalidity = 2
    counts = fetching.poll(user.pk, account_id, today=TODAY)
    assert counts["stored"] == 0
    assert counts["already_had"] == 1
    assert len(stored(user)) == 1


def test_a_message_too_large_is_listed_with_its_headers_and_its_body_is_never_fetched(
    mailbox, imap, settings
):
    settings.DOCUMENT_MAX_BYTES = 200
    user, account_id = mailbox
    uid = imap.add(message("no-reply@ashbyhq.com", body="x" * 500, subject="Big"), RECENT)
    counts = fetching.poll(user.pk, account_id, today=TODAY)
    assert counts["too_large"] == 1
    [kept] = stored(user)
    assert kept.outcome == FetchOutcome.TOO_LARGE
    assert kept.subject == "Big"
    assert kept.text == ""
    with tenant_context(user.pk):
        assert not MailMessageBlob.objects.exists()
    bodies = [c for c in imap.commands if c[0] == "FETCH" and "BODY.PEEK[]" in c[2]]
    assert bodies == []
    assert kept.uid == uid


def test_a_long_backfill_is_done_over_several_runs(mailbox, imap, monkeypatch):
    monkeypatch.setattr(fetching, "BODIES_PER_RUN", 2)
    user, account_id = mailbox
    for number in range(5):
        imap.add(message("no-reply@ashbyhq.com", subject=f"Message {number}"), RECENT)
    first = fetching.poll(user.pk, account_id, today=TODAY)
    assert first["stored"] == 2
    assert first["more"] == 1
    assert account_of(user).backfill_done_at is None
    fetching.poll(user.pk, account_id, today=TODAY)
    last = fetching.poll(user.pk, account_id, today=TODAY)
    assert last["more"] == 0
    assert len(stored(user)) == 5
    assert account_of(user).backfill_done_at is not None


def test_mail_from_a_company_applied_to_later_is_fetched_on_the_next_run(mailbox, imap):
    user, account_id = mailbox
    Company.objects.create(name="Later Example", site="https://later.test")
    imap.add(message("Recruiter <recruiter@later.test>"), RECENT - timedelta(days=10))
    fetching.poll(user.pk, account_id, today=TODAY)
    assert stored(user) == []
    with tenant_context(user.pk):
        Application.objects.create(
            company_name="Later Example Inc.", role_title="Analyst", last_activity_at=TODAY
        )
    counts = fetching.poll(user.pk, account_id, today=TODAY)
    assert counts["stored"] == 1
    assert stored(user)[0].admitted_because == "application"


def test_a_refused_password_waits_before_the_next_try(mailbox, imap):
    user, account_id = mailbox
    imap.password = "revoked"
    counts = fetching.poll(user.pk, account_id, today=TODAY)
    assert counts["failed"] == 1
    account = account_of(user)
    assert account.status == "failed"
    assert account.last_error == "auth_failed"
    assert fetching.due(user.pk, timezone.now()) == []
    assert fetching.due(user.pk, timezone.now() + timedelta(hours=13)) == [account_id]


def test_the_scheduled_run_reads_every_due_mailbox_and_records_itself(mailbox, imap, make_user):
    user, _ = mailbox
    imap.add(message("no-reply@ashbyhq.com"), timezone.now().date())
    make_user(role=Role.DEMO)
    poll_mailboxes()
    run = TaskRun.objects.get(name="mailbox.poll")
    assert run.outcome == "ok"
    assert run.counts["mailboxes"] == 1
    assert run.counts["stored"] == 1
    assert len(stored(user)) == 1


def test_a_disconnected_mailbox_keeps_what_was_read(mailbox, imap):
    user, account_id = mailbox
    imap.add(message("no-reply@ashbyhq.com"), RECENT)
    fetching.poll(user.pk, account_id, today=TODAY)
    with tenant_context(user.pk):
        MailAccount.objects.filter(pk=account_id).delete()
        kept = MailMessage.objects.get()
    assert kept.account_id is None


def test_the_password_is_not_in_anything_stored(mailbox, imap):
    user, account_id = mailbox
    imap.add(message("no-reply@ashbyhq.com"), RECENT)
    fetching.poll(user.pk, account_id, today=TODAY)
    with tenant_context(user.pk):
        account = MailAccount.objects.get()
        assert PASSWORD not in str(account.cursor)
        assert PASSWORD.encode() not in bytes(account.sealed_credential)
        assert account.address == ADDRESS


@pytest.fixture(autouse=True)
def _no_real_today(monkeypatch):
    # The scheduled run uses the clock; the others pass TODAY. Both are real dates.
    assert isinstance(TODAY, date)
