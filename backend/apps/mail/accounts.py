"""Connecting a mailbox: sealing the login, and the mail reader's first look at it.

The api seals and stores; only the mail reader opens the credential and talks to the server.
Every function says where it runs. Network calls happen outside any tenant context, because a
tenant context is an open transaction.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta

from django.utils import timezone

from apps.mail import reader, sealing
from apps.mail.models import AccountStatus, MailAccount
from apps.mail.providers import IMAP_PORT, PROVIDERS
from apps.tenancy.context import tenant_context

DEFAULT_FOLDERS = ["INBOX"]
# How long to wait before trying a mailbox again after a failure. A refused password will not
# start working by itself, so asking often only risks the provider locking the account.
RETRY_AFTER = {
    "auth_failed": timedelta(hours=12),
    "does_not_open": timedelta(hours=12),
    "not_set_up": timedelta(hours=1),
    "host_refused": timedelta(hours=12),
    "folder_missing": timedelta(hours=6),
}
RETRY_AFTER_OTHER = timedelta(hours=1)


class NotSetUp(Exception):
    """This server has no public key, so it cannot store a mailbox password."""


def seal_login(provider: str, address: str, password: str) -> bytes:
    """In the api. The whole login, sealed; the password is not kept anywhere else."""
    key = sealing.public_key()
    if key is None:
        raise NotSetUp
    credential = sealing.Credential(
        host=PROVIDERS[provider].host, port=IMAP_PORT, username=address, password=password
    )
    return sealing.seal(credential, key)


@contextmanager
def opened(sealed: bytes) -> Iterator[reader.Mailbox]:
    """In the mail reader, outside a tenant context: a logged-in, read-only session."""
    try:
        key = sealing.private_key()
    except sealing.SealingError as error:
        raise reader.MailError("not_set_up") from error
    if key is None:
        raise reader.MailError("not_set_up")
    try:
        credential = sealing.unseal(sealed, key)
    except sealing.SealingError as error:
        raise reader.MailError("does_not_open") from error
    with reader.connect(credential) as mailbox:
        yield mailbox


def record_attempt(account: MailAccount, error: str, now: datetime | None = None) -> None:
    """In the tenant context. What the latest attempt found, and when to look again."""
    now = now or timezone.now()
    account.checked_at = now
    account.last_error = error
    if error:
        account.status = AccountStatus.FAILED
        account.next_poll_at = now + RETRY_AFTER.get(error, RETRY_AFTER_OTHER)
    else:
        account.status = AccountStatus.CONNECTED
        account.connected_at = account.connected_at or now
    account.save(
        update_fields=[
            "checked_at",
            "last_error",
            "status",
            "next_poll_at",
            "connected_at",
            "updated_at",
        ]
    )


def check(user_id: int, account_id: int) -> str:
    """In the mail reader. Log in and open each folder; record what happened.

    Returns the error code, or "" when the mailbox is readable.
    """
    with tenant_context(user_id):
        account = MailAccount.objects.filter(pk=account_id).first()
        if account is None:
            return "gone"
        sealed, folders = bytes(account.sealed_credential), list(account.folders)
    error = ""
    try:
        with opened(sealed) as mailbox:
            for folder in folders:
                mailbox.open(folder)
    except reader.MailError as failure:
        error = failure.code
    with tenant_context(user_id):
        account = MailAccount.objects.filter(pk=account_id).first()
        if account is not None:
            record_attempt(account, error)
    return error
