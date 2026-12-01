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
