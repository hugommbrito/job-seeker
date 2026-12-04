"""Replaying a set of messages through the whole pipeline, in a clean, temporary account.

Plan, Phase 4, acceptance: `manage.py mail_replay` loads fixtures into a clean tenant and yields
the expected proposals, including two messages with the same subject and sender that differ only
by the role named in the body.

A set names the applications to start from and, for each message, its sender, subject, date
and body (text, HTML or a whole .eml) and what should come of it. The replay makes a new member
account, creates the applications, admits each message through the same sender list as the
mail reader (no mail server is involved), reads it, proposes, compares, and deletes the account
and everything it owned. A message may carry a scripted answer, which stands in for the model:
a made-up set runs in a test that way; a real set is read by the real model, with paid calls.

A real set lives in `private/`, never in the repository (project rule 1).
"""

from __future__ import annotations

import base64
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from email.message import EmailMessage
from email.utils import format_datetime
from pathlib import Path
from typing import Any, Literal

import pydantic
from django.contrib.auth.hashers import make_password
from django.db import transaction

from apps.accounts.models import Role, User
from apps.applications import services as applications
from apps.applications.models import Contact, Stage
from apps.llm.gateway import Gateway, GatewayRequest, GatewayResult, Usage
from apps.llm.models import CallOutcome
from apps.mail import proposing, reading
from apps.mail.models import (
    FetchOutcome,
    MailMessage,
    MailMessageBlob,
    MailProposal,
    MailReading,
    ReadingStatus,
)
from apps.mail.parsing import parse
from apps.mail.reading import MailClassification, model_input
from apps.mail.senders import admitting, for_person
from apps.tenancy.classification import tenant_models
from apps.tenancy.context import tenant_context


class _Strict(pydantic.BaseModel):
    model_config = pydantic.ConfigDict(extra="forbid")


class ReplayApplication(_Strict):
    key: str
    company_name: str
    role_title: str
    stage: Literal[
        "saved", "preparing", "applied", "confirmed", "recruiter", "interviews", "offer"
    ] = "applied"
    # Addresses of people at the company, recorded as contacts: how a company that is in no
    # catalog gets its domain on the sender list.
    contacts: list[str] = []


class Expected(_Strict):
    # False: the sender list should keep this message out.
    admitted: bool = True
    kind: str | None = None
    # The application's key it should be linked to, or none.
    application: str | None = None
    link: Literal["matched", "ambiguous", "none"] | None = None


class ReplayMessage(_Strict):
    key: str
    sender: str
    subject: str
    date: datetime
    # One of these is the body: plain text, HTML, or a whole message in base64.
    text: str | None = None
    html: str | None = None
    eml_base64: str | None = None
    expect: Expected
    # What a faithful model answers. Used unless the replay is told to ask the model.
    answer: dict[str, Any] | None = None

    @pydantic.model_validator(mode="after")
    def _one_body(self) -> ReplayMessage:
        bodies = [value for value in (self.text, self.html, self.eml_base64) if value is not None]
        if len(bodies) != 1:
            raise ValueError("a message needs exactly one of text, html, eml_base64")
        if self.answer is not None:
            MailClassification.model_validate(self.answer)
        return self

    def raw(self) -> bytes:
        if self.eml_base64 is not None:
            return base64.b64decode(self.eml_base64)
        message = EmailMessage()
        message["From"] = self.sender
        message["To"] = "replay@replay.invalid"
        message["Subject"] = self.subject
        message["Date"] = format_datetime(self.date)
        message["Message-ID"] = f"<replay-{self.key}@replay.invalid>"
        if self.html is not None:
            message.set_content(self.html, subtype="html")
        else:
            message.set_content(self.text or "")
        return message.as_bytes()


class ReplaySet(_Strict):
    name: str
    synthetic: bool = False
    applications: list[ReplayApplication]
    messages: list[ReplayMessage]

    @pydantic.model_validator(mode="after")
    def _keys(self) -> ReplaySet:
        known = {application.key for application in self.applications}
        for message in self.messages:
            if message.expect.application is not None and message.expect.application not in known:
                raise ValueError(f"{message.key}: no application {message.expect.application!r}")
        return self


@dataclass
class Replayed:
    key: str
    expected: Expected
    admitted: bool
    kind: str = ""
    link: str = ""
    application: str | None = None
    issues: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems


class _Scripted:
    """Answers the inputs it has a script for; asks the real gateway, if any, for the rest."""

    def __init__(self, answers: dict[str, dict[str, Any]], real: Gateway | None) -> None:
        self.answers, self.real = answers, real

    def run(self, request: GatewayRequest) -> GatewayResult:
        answer = self.answers.get(request.content)
        if answer is not None:
            output = MailClassification.model_validate(answer)
            return GatewayResult(CallOutcome.OK, output=output, model="scripted", usage=Usage())
        if self.real is None:
            return GatewayResult(CallOutcome.UNAVAILABLE, error="no_gateway")
        return self.real.run(request)


def calls_needed(data: ReplaySet, *, ask_model: bool) -> int:
    """The model calls a replay makes, if the sender list does what the set expects."""
    return sum(
        1
        for message in data.messages
        if message.expect.admitted and (ask_model or message.answer is None)
    )


def _start(data: ReplaySet) -> User:
    user = User(
        email=f"mail-replay-{uuid.uuid4().hex[:12]}@replay.invalid",
        role=Role.MEMBER,
        password=make_password(None),
    )
    user.save()
    return user


def forget(user: User) -> None:
    """Delete the replay's account and everything it owned, as it would see them."""
    with tenant_context(user.pk), transaction.atomic():
        for model in tenant_models():
            model._default_manager.all().delete()
        user.delete()


def _load(user: User, data: ReplaySet) -> tuple[dict[str, int], dict[str, int | None]]:
    """In the account's tenant context: the applications, then each message the list admits."""
    keys: dict[str, int] = {}
    for item in data.applications:
        created = applications.create_application(
            applications.NewApplication(
                company_name=item.company_name, role_title=item.role_title, stage=Stage(item.stage)
            )
        )
        for address in item.contacts:
            Contact.objects.create(application=created, name="Replay contact", email=address)
        keys[item.key] = created.pk
    listed = for_person()
    stored: dict[str, int | None] = {}
    for index, entry in enumerate(data.messages, start=1):
        raw = entry.raw()
        parsed = parse(raw)
        sender = admitting(listed, parsed.from_address)
        if sender is None:
            stored[entry.key] = None
            continue
        message = MailMessage.objects.create(
            folder="replay",
            uidvalidity=0,
            uid=index,
            message_key=f"{parsed.key}#{entry.key}",
            from_address=parsed.from_address,
            from_name=parsed.from_name,
            subject=parsed.subject,
            sent_at=parsed.sent_at,
            admitted_by=sender.value,
            admitted_because=sender.reason,
            authentication=parsed.authentication.as_json(),
            text=parsed.text,
            truncated=parsed.truncated,
            size=len(raw),
            outcome=FetchOutcome.STORED,
        )
        MailMessageBlob.objects.create(message=message, raw=raw)
        stored[entry.key] = message.pk
    return keys, stored


def _compare(item: ReplayMessage, message_id: int | None, keys: dict[str, int]) -> Replayed:
    """In the tenant context."""
    names = {application_id: key for key, application_id in keys.items()}
    expected = item.expect
    result = Replayed(item.key, expected, admitted=message_id is not None)
    if message_id is None:
        if expected.admitted:
            result.problems.append("the sender list kept it out")
        return result
    if not expected.admitted:
        result.problems.append("the sender list let it in")
    found = MailReading.objects.filter(message_id=message_id).first()
    if found is None or found.status != ReadingStatus.READ:
        why = found.not_evaluated if found is not None else "never read"
        result.problems.append(f"not read ({why})")
        return result
    result.kind, result.issues = found.kind, list(found.issues or [])
    if expected.kind is not None and found.kind != expected.kind:
        result.problems.append(f"kind {found.kind}, expected {expected.kind}")
    proposal = MailProposal.objects.filter(message_id=message_id).first()
    if proposal is None:
        result.problems.append("no proposal")
        return result
    result.link = proposal.link
    result.application = names.get(proposal.application_id) if proposal.application_id else None
    link = expected.link or ("matched" if expected.application else None)
    if link is not None and proposal.link != link:
        result.problems.append(f"link {proposal.link}, expected {link}")
    if expected.application is not None and result.application != expected.application:
        result.problems.append(f"linked to {result.application}, expected {expected.application}")
    return result


def replay(data: ReplaySet, *, ask_model: bool = False, keep: bool = False) -> list[Replayed]:
    """Run the set in a new account; delete the account afterwards unless ``keep``."""
    from apps.llm import gateway as gateway_module

    user = _start(data)
    try:
        with tenant_context(user.pk):
            keys, stored = _load(user, data)
            scripts: dict[str, dict[str, Any]] = {}
            if not ask_model:
                for item in data.messages:
                    message_id = stored.get(item.key)
                    if item.answer is not None and message_id is not None:
                        content = model_input(MailMessage.objects.get(pk=message_id))
                        scripts[content] = item.answer
        gateway = _Scripted(scripts, gateway_module.get_gateway())
        for message_id in stored.values():
            if message_id is not None:
                reading.read(user.pk, message_id, gateway=gateway)
        proposing.propose_for(user.pk)
        with tenant_context(user.pk):
            return [_compare(item, stored[item.key], keys) for item in data.messages]
    finally:
        if not keep:
            forget(user)


def load_set(text: str) -> ReplaySet:
    return ReplaySet.model_validate_json(text)


def read_set(path: str) -> str:
    return Path(path).read_text(encoding="utf-8")
