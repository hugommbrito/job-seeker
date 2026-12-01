"""Fixtures for email reading: a key pair, a stand-in IMAP server and a connected mailbox."""

from __future__ import annotations

from datetime import date

import pytest
from django.conf import settings
from nacl.public import PrivateKey

from apps.mail import accounts, reader, sealing
from apps.mail.models import AccountStatus, MailAccount
from apps.tenancy.context import tenant_context
from tests.fakes import FakeImapServer

PASSWORD = "app-password"
ADDRESS = "person@example.test"


@pytest.fixture
def mail_keys(monkeypatch, tmp_path):
    """A key pair: the public half in the settings, the private half as the reader's file."""
    private = PrivateKey.generate()
    key_file = tmp_path / "private_key"
    key_file.write_text(sealing.encode_key(bytes(private)) + "\n")
    monkeypatch.setenv("MAIL_SEAL_PRIVATE_KEY_FILE", str(key_file))
    monkeypatch.setattr(
        settings, "MAIL_SEAL_PUBLIC_KEY", sealing.encode_key(bytes(private.public_key))
    )
    return private


@pytest.fixture
def imap(monkeypatch):
    server = FakeImapServer(username=ADDRESS, password=PASSWORD)
    monkeypatch.setattr(reader, "IMAP_CLASS", server.connect)
    return server


@pytest.fixture
def mailbox(make_user, mail_keys, imap):
    """A member with a connected Gmail mailbox that reads INBOX. Returns (user, account id)."""
    user = make_user()
    with tenant_context(user.pk):
        account = MailAccount.objects.create(
            provider="gmail",
            address=ADDRESS,
            sealed_credential=accounts.seal_login("gmail", ADDRESS, PASSWORD),
            folders=["INBOX"],
            status=AccountStatus.CONNECTED,
        )
    return user, account.pk


def message(
    sender: str,
    subject: str = "Your application",
    body: str = "Thank you for applying.",
    *,
    message_id: str | None = None,
    sent: str = "Mon, 30 Nov 2026 10:00:00 +0000",
    extra: str = "",
) -> bytes:
    """A plain-text message as a server stores it."""
    identifier = message_id or f"<{abs(hash((sender, subject, body)))}@example.test>"
    return (
        f"{extra}From: {sender}\r\nTo: {ADDRESS}\r\nSubject: {subject}\r\n"
        f"Message-ID: {identifier}\r\nDate: {sent}\r\n"
        f"Content-Type: text/plain; charset=utf-8\r\n\r\n{body}\r\n"
    ).encode()


TODAY = date(2026, 12, 1)


# One made-up message of each kind, with the answer a faithful model gives for it. The
# companies are placeholders; no message is a real one.
SYNTHETIC: list[dict] = [
    {
        "sender": "Example Corp Hiring <no-reply@ashbyhq.com>",
        "subject": "Thank you for applying to Example Corp",
        "body": "Hi,\n\nThank you for applying for the Data Analyst role at Example Corp. "
        "We have received your application and will review it shortly.",
        "answer": {
            "kind": "confirmation",
            "kind_quote": "We have received your application",
            "company": "Example Corp",
            "company_quote": "Example Corp",
            "role": "Data Analyst",
            "role_quote": "the Data Analyst role",
            "dates": [],
            "confidence": "high",
        },
    },
    {
        "sender": "Example Corp Hiring <no-reply@ashbyhq.com>",
        "subject": "Your application to Example Corp",
        "body": "Thank you for your interest in the Senior Data Analyst position at Example "
        "Corp. After careful review, we have decided not to move forward with your "
        "application at this time.",
        "answer": {
            "kind": "rejection",
            "kind_quote": "we have decided not to move forward with your application",
            "company": "Example Corp",
            "company_quote": "Example Corp",
            "role": "Senior Data Analyst",
            "role_quote": "the Senior Data Analyst position",
            "dates": [],
            "confidence": "high",
        },
    },
    {
        "sender": "Sam at Second Example <sam@secondexample.test>",
        "subject": "Interview for Analytics Engineer",
        "body": "We would like to invite you to a 45-minute interview for the Analytics "
        "Engineer role at Second Example Ltd on December 8, 2026 at 14:00 ET.",
        "answer": {
            "kind": "interview_invite",
            "kind_quote": "We would like to invite you to a 45-minute interview",
            "company": "Second Example Ltd",
            "company_quote": "Second Example Ltd",
            "role": "Analytics Engineer",
            "role_quote": "the Analytics Engineer role",
            "dates": [
                {
                    "date": "2026-12-08",
                    "time": "14:00",
                    "timezone": "ET",
                    "what": "interview",
                    "quote": "December 8, 2026 at 14:00 ET",
                }
            ],
            "confidence": "high",
        },
    },
    {
        "sender": "Example Corp <no-reply@hackerrankforwork.com>",
        "subject": "Your Example Corp assessment",
        "body": "Example Corp has invited you to complete a take-home assessment for the Data "
        "Analyst role. Please submit it by December 10, 2026.",
        "answer": {
            "kind": "take_home",
            "kind_quote": "invited you to complete a take-home assessment",
            "company": "Example Corp",
            "company_quote": "Example Corp",
            "role": "Data Analyst",
            "role_quote": "the Data Analyst role",
            "dates": [
                {
                    "date": "2026-12-10",
                    "time": None,
                    "timezone": None,
                    "what": "deadline",
                    "quote": "by December 10, 2026",
                }
            ],
            "confidence": "high",
        },
    },
    {
        "sender": "Sam at Second Example <sam@secondexample.test>",
        "subject": "Next steps",
        "body": "Thanks for your time on the Analytics Engineer process at Second Example Ltd. "
        "Could you share a few times that work for you next week?",
        "answer": {
            "kind": "availability_request",
            "kind_quote": "Could you share a few times that work for you next week?",
            "company": "Second Example Ltd",
            "company_quote": "Second Example Ltd",
            "role": "Analytics Engineer",
            "role_quote": "the Analytics Engineer process",
            "dates": [],
            "confidence": "medium",
        },
    },
    {
        "sender": "Sam at Second Example <sam@secondexample.test>",
        "subject": "Offer: Analytics Engineer",
        "body": "We are delighted to offer you the position of Analytics Engineer at Second "
        "Example Ltd, starting January 11, 2027.",
        "answer": {
            "kind": "offer",
            "kind_quote": "We are delighted to offer you the position",
            "company": "Second Example Ltd",
            "company_quote": "Second Example Ltd",
            "role": "Analytics Engineer",
            "role_quote": "the position of Analytics Engineer",
            "dates": [
                {
                    "date": "2027-01-11",
                    "time": None,
                    "timezone": None,
                    "what": "start",
                    "quote": "starting January 11, 2027",
                }
            ],
            "confidence": "high",
        },
    },
    {
        "sender": "Jobs <jobs-noreply@linkedin.com>",
        "subject": "New jobs for you",
        "body": "Ten new jobs match your alert. Unsubscribe at any time.",
        "answer": {
            "kind": "other",
            "kind_quote": "Ten new jobs match your alert.",
            "company": None,
            "company_quote": "",
            "role": None,
            "role_quote": "",
            "dates": [],
            "confidence": "high",
        },
    },
]


@pytest.fixture
def mail_model(monkeypatch):
    """The email classifier: answers each message from SYNTHETIC by its subject, or with
    ``fake.override`` when a test sets it (an answer, or a GatewayResult)."""
    from apps.llm import gateway as gateway_module
    from apps.llm.gateway import GatewayResult, Usage
    from apps.llm.models import CallOutcome
    from apps.mail.reading import MailClassification
    from tests.fakes import FakeGateway

    fake = FakeGateway()
    fake.override = None
    answers = {item["subject"]: item["answer"] for item in SYNTHETIC}

    def answer(request):
        if fake.override is not None:
            if isinstance(fake.override, GatewayResult):
                return fake.override
            output = MailClassification.model_validate(fake.override)
        else:
            subject = request.content.split("\nSubject: ", 1)[1].split("\n", 1)[0]
            output = MailClassification.model_validate(answers[subject])
        return GatewayResult(
            CallOutcome.OK, output=output, model="claude-opus-5-5", usage=Usage(700, 120)
        )

    fake.answer = answer
    monkeypatch.setattr(gateway_module, "get_gateway", lambda: fake)
    return fake


def synthetic(item: dict) -> bytes:
    return message(item["sender"], subject=item["subject"], body=item["body"])
