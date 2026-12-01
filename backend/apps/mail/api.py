"""Email reading's API: connecting a mailbox.

The password arrives once, is sealed in this request and is never returned, logged or stored
as typed (``apps.mail.accounts``). The api cannot open it again: only the mail reader holds the
key. Reads are open to the demo account, which has no mailbox; every write is denied to it.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Annotated, Literal

from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import IntegrityError, transaction
from django.http import HttpRequest
from django.shortcuts import get_object_or_404
from ninja import Field, Router, Schema, Status
from ninja.errors import HttpError
from pydantic import AfterValidator, StringConstraints

from apps.accounts.demo import demo_denied, demo_readable
from apps.mail import accounts
from apps.mail.models import ACCOUNT_ERRORS, AccountStatus, MailAccount, MailSender, SenderStatus
from apps.mail.providers import PROVIDERS
from apps.mail.sealing import public_key
from apps.mail.senders import FREE_MAIL, domain_of
from apps.mail.tasks import check_account
from apps.tenancy.context import current_user_id

router = Router(tags=["email"])

# A person reads their inbox and perhaps a folder their filters file job mail into.
MAX_FOLDERS = 5
# Printable ASCII: a name outside it would need IMAP's modified UTF-7, which is not supported.
_FOLDER = re.compile(r"^[\x20-\x7e]{1,100}$")


def _folder_names(names: list[str]) -> list[str]:
    cleaned = []
    for name in names:
        name = name.strip()
        if not _FOLDER.match(name):
            raise ValueError("A folder name must be plain letters, digits and punctuation.")
        if name not in cleaned:
            cleaned.append(name)
    if not cleaned:
        raise ValueError("Read at least one folder.")
    if len(cleaned) > MAX_FOLDERS:
        raise ValueError(f"Read at most {MAX_FOLDERS} folders.")
    return cleaned


def _provider(key: str) -> str:
    if key not in PROVIDERS:
        raise ValueError("Pick one of the mail providers listed.")
    return key


def _address(value: str) -> str:
    value = value.strip().lower()
    try:
        validate_email(value)
    except ValidationError as error:
        raise ValueError("is not an email address") from error
    return value


Folders = Annotated[list[str], AfterValidator(_folder_names)]
ProviderKey = Annotated[str, AfterValidator(_provider)]
Address = Annotated[str, StringConstraints(max_length=254), AfterValidator(_address)]
Password = Annotated[str, StringConstraints(min_length=1, max_length=200)]


class ProviderOut(Schema):
    key: str
    label: str
    host: str
    help: str


class MailSetupOut(Schema):
    # False until the server has the public key; connecting is refused until then.
    available: bool
    providers: list[ProviderOut]


class MailAccountOut(Schema):
    id: int
    provider: str
    address: str
    folders: list[str]
    status: AccountStatus
    last_error: str
    # The error in words, for the person; empty when there is none.
    error_text: str
    connected_at: datetime | None
    checked_at: datetime | None
    backfill_done_at: datetime | None
    suggest_senders: bool
    # Messages read from it so far.
    message_count: int


class MailAccountIn(Schema):
    provider: ProviderKey
    address: Address
    password: Password
    folders: Folders = Field(default_factory=lambda: list(accounts.DEFAULT_FOLDERS))


class MailAccountPatch(Schema):
    # A new app password, after the old one was revoked.
    password: Password | None = None
    folders: Folders | None = None
    suggest_senders: bool | None = None


def _out(account: MailAccount) -> MailAccountOut:
    return MailAccountOut(
        id=account.pk,
        provider=account.provider,
        address=account.address,
        folders=list(account.folders),
        status=AccountStatus(account.status),
        last_error=account.last_error,
        error_text=ACCOUNT_ERRORS.get(account.last_error, ""),
        connected_at=account.connected_at,
        checked_at=account.checked_at,
        backfill_done_at=account.backfill_done_at,
        suggest_senders=account.suggest_senders,
        message_count=account.messages.count(),
    )


def _check_soon(account: MailAccount) -> None:
    user_id, account_id = current_user_id(), account.pk
    transaction.on_commit(lambda: check_account.delay(user_id, account_id), robust=True)


def _seal(provider: str, address: str, password: str) -> bytes:
    try:
        return accounts.seal_login(provider, address, password)
    except accounts.NotSetUp as error:
        raise HttpError(503, "Email reading is not set up on this server yet.") from error


@router.get("/setup", response=MailSetupOut)
@demo_readable
def setup(request: HttpRequest) -> MailSetupOut:
    """Whether a mailbox can be connected here, and to which providers."""
    return MailSetupOut(
        available=public_key() is not None,
        providers=[
            ProviderOut(key=p.key, label=p.label, host=p.host, help=p.help)
            for p in PROVIDERS.values()
        ],
    )


@router.get("/accounts", response=list[MailAccountOut])
@demo_readable
def list_accounts(request: HttpRequest) -> list[MailAccountOut]:
    return [_out(account) for account in MailAccount.objects.order_by("created_at")]


@router.post("/accounts", response={201: MailAccountOut})
@demo_denied
def connect(request: HttpRequest, payload: MailAccountIn) -> Status[MailAccountOut]:
    """Store the login sealed, and have the mail reader try it."""
    address = payload.address
    sealed = _seal(payload.provider, address, payload.password)
    try:
        with transaction.atomic():
            account = MailAccount.objects.create(
                provider=payload.provider,
                address=address,
                sealed_credential=sealed,
                folders=payload.folders,
            )
    except IntegrityError as error:
        raise HttpError(409, "This mailbox is already connected.") from error
    _check_soon(account)
    return Status(201, _out(account))


@router.patch("/accounts/{int:account_id}", response=MailAccountOut)
@demo_denied
def change(request: HttpRequest, account_id: int, payload: MailAccountPatch) -> MailAccountOut:
    account = get_object_or_404(MailAccount, pk=account_id)
    recheck = False
    if payload.password is not None:
        account.sealed_credential = _seal(account.provider, account.address, payload.password)
        recheck = True
    if payload.folders is not None and payload.folders != account.folders:
        account.folders = payload.folders
        recheck = True
    if payload.suggest_senders is not None:
        account.suggest_senders = payload.suggest_senders
    if recheck:
        account.status, account.last_error, account.next_poll_at = (
            AccountStatus.CONNECTING,
            "",
            None,
        )
    account.save()
    if recheck:
        _check_soon(account)
    return _out(account)


@router.delete("/accounts/{int:account_id}", response={204: None})
@demo_denied
def disconnect(request: HttpRequest, account_id: int) -> Status[None]:
    """The sealed login is deleted and the mailbox is not read again. What was already read
    stays, with the applications it was attached to."""
    get_object_or_404(MailAccount, pk=account_id).delete()
    return Status(204, None)


# --- Senders the person decided about


class SenderOut(Schema):
    id: int
    value: str
    status: SenderStatus
    added_by_hand: bool
    matched: int
    subjects: list[str]
    last_seen_at: datetime | None


class SenderIn(Schema):
    # A domain, which lets in its subdomains too, or one address.
    value: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=254)]


class SenderPatch(Schema):
    status: Literal["approved", "declined"]


def _sender_out(sender: MailSender) -> SenderOut:
    return SenderOut(
        id=sender.pk,
        value=sender.value,
        status=SenderStatus(sender.status),
        added_by_hand=sender.added_by_hand,
        matched=sender.matched,
        subjects=list(sender.subjects or []),
        last_seen_at=sender.last_seen_at,
    )


@router.get("/senders", response=list[SenderOut])
@demo_readable
def list_senders(request: HttpRequest) -> list[SenderOut]:
    """Suggested first, then approved, then declined; most matched first within each."""
    order: dict[str, int] = {"suggested": 0, "approved": 1, "declined": 2}
    senders = sorted(
        MailSender.objects.all(), key=lambda sender: (order[sender.status], -sender.matched)
    )
    return [_sender_out(sender) for sender in senders]


@router.post("/senders", response={201: SenderOut})
@demo_denied
def add_sender(request: HttpRequest, payload: SenderIn) -> Status[SenderOut]:
    """Read this sender from now on, its last 90 days included."""
    value = payload.value.lower()
    if "@" in value:
        address = value
        try:
            validate_email(address)
        except ValidationError as error:
            raise HttpError(422, "That is not an email address or a domain.") from error
    else:
        value = domain_of(value)
        if not value:
            raise HttpError(422, "That is not an email address or a domain.")
        if value in FREE_MAIL:
            raise HttpError(422, "Anyone can have an address there: add the one address instead.")
    sender, _ = MailSender.objects.update_or_create(
        value=value,
        defaults={"status": SenderStatus.APPROVED, "added_by_hand": True},
    )
    return Status(201, _sender_out(sender))


@router.patch("/senders/{int:sender_id}", response=SenderOut)
@demo_denied
def decide_sender(request: HttpRequest, sender_id: int, payload: SenderPatch) -> SenderOut:
    sender = get_object_or_404(MailSender, pk=sender_id)
    sender.status = payload.status
    sender.save(update_fields=["status", "updated_at"])
    return _sender_out(sender)
