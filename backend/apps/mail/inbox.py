"""The inbox's API: what each message would change, and the person's decision on it.

Mounted under ``/mail``. Reads are open to the demo account; approving and dismissing are
denied to it. A message's text is untrusted data: it is returned as text for the client to
render as text, and nothing in it is followed.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Literal

from django.db.models import Q, QuerySet
from django.http import HttpRequest
from django.shortcuts import get_object_or_404
from ninja import Router, Schema
from ninja.errors import HttpError
from pydantic import StringConstraints

from apps.accounts.demo import demo_denied, demo_readable
from apps.applications.models import Application
from apps.mail import proposing
from apps.mail.models import (
    FetchOutcome,
    MailKind,
    MailMessage,
    MailProposal,
    MailReading,
    ProposalStatus,
    ReadingStatus,
)

router = Router(tags=["email"])

# A list is the most recent of a status; older decided proposals are history nobody scrolls.
LISTED = 200


class AuthenticationOut(Schema):
    # Who checked, as the person's provider named itself; empty when it recorded nothing.
    by: str
    dkim: str
    spf: str
    dmarc: str


class MessageOut(Schema):
    id: int
    from_address: str
    from_name: str
    subject: str
    sent_at: datetime | None
    # Why its sender is on the list: ats, scheduling, assessment, job_board, application,
    # watchlist or approved.
    admitted_because: str
    too_large: bool
    authentication: AuthenticationOut


class ProposedDateOut(Schema):
    date: date
    time: str | None
    timezone: str | None
    what: str
    quote: str


class ReadingOut(Schema):
    status: ReadingStatus
    # Why it was not read, when it was not: a model call's outcome or "too_large".
    not_evaluated: str
    kind: MailKind | None
    kind_label: str
    kind_quote: str
    company: str
    company_quote: str
    role: str
    role_quote: str
    dates: list[ProposedDateOut]
    confidence: str
    issues: list[str]


class ApplicationRef(Schema):
    id: int
    company_name: str
    role_title: str
    stage: str
    outcome: str


class CandidateOut(Schema):
    application: ApplicationRef
    score: float
    why: list[str]


class ProposalOut(Schema):
    id: int
    status: ProposalStatus
    created_at: datetime
    decided_at: datetime | None
    message: MessageOut
    reading: ReadingOut | None
    link: str
    application: ApplicationRef | None
    candidates: list[CandidateOut]
    target_stage: str
    target_outcome: str
    # What approving does to the linked application: {"stage": ...} or {"outcome": ...}, or
    # nothing when the email would only be attached.
    change: dict[str, str]
    result: dict[str, object]


class ProposalDetail(ProposalOut):
    text: str
    truncated: bool


class InboxCounts(Schema):
    pending: int
    # Fetched and not read by the model yet: waiting for a gateway or the day's allowance.
    unread: int


def _application(application: Application) -> ApplicationRef:
    return ApplicationRef(
        id=application.pk,
        company_name=application.company_name,
        role_title=application.role_title,
        stage=application.stage,
        outcome=application.outcome,
    )


def _reading(reading: MailReading | None) -> ReadingOut | None:
    if reading is None:
        return None
    kind = MailKind(reading.kind) if reading.kind in MailKind.values else None
    return ReadingOut(
        status=ReadingStatus(reading.status),
        not_evaluated=reading.not_evaluated,
        kind=kind,
        kind_label=kind.label if kind else "",
        kind_quote=reading.kind_quote,
        company=reading.company,
        company_quote=reading.company_quote,
        role=reading.role,
        role_quote=reading.role_quote,
        dates=[ProposedDateOut(**entry) for entry in reading.dates or []],
        confidence=reading.confidence,
        issues=list(reading.issues or []),
    )


def _message(message: MailMessage) -> MessageOut:
    auth = message.authentication or {}
    return MessageOut(
        id=message.pk,
        from_address=message.from_address,
        from_name=message.from_name,
        subject=message.subject,
        sent_at=message.sent_at,
        admitted_because=message.admitted_because,
        too_large=message.outcome == FetchOutcome.TOO_LARGE,
        authentication=AuthenticationOut(
            by=str(auth.get("by") or ""),
            dkim=str(auth.get("dkim") or ""),
            spf=str(auth.get("spf") or ""),
            dmarc=str(auth.get("dmarc") or ""),
        ),
    )


def _out(proposal: MailProposal, applications: dict[int, Application]) -> ProposalOut:
    message = proposal.message
    linked = applications.get(proposal.application_id) if proposal.application_id else None
    change = (
        proposing.change_for(linked, proposal.target_stage, proposal.target_outcome)
        if linked is not None and proposal.status == ProposalStatus.PENDING
        else {}
    )
    return ProposalOut(
        id=proposal.pk,
        status=ProposalStatus(proposal.status),
        created_at=proposal.created_at,
        decided_at=proposal.decided_at,
        message=_message(message),
        reading=_reading(getattr(message, "reading", None)),
        link=proposal.link,
        application=_application(linked) if linked is not None else None,
        candidates=[
            CandidateOut(
                application=_application(applications[entry["application_id"]]),
                score=entry["score"],
                why=entry["why"],
            )
            for entry in proposal.candidates or []
            if entry.get("application_id") in applications
        ],
        target_stage=proposal.target_stage,
        target_outcome=proposal.target_outcome,
        change=change,
        result=proposal.result or {},
    )


def _applications_of(proposals: list[MailProposal]) -> dict[int, Application]:
    ids: set[int] = set()
    for proposal in proposals:
        if proposal.application_id:
            ids.add(proposal.application_id)
        ids.update(entry["application_id"] for entry in proposal.candidates or [])
    return {application.pk: application for application in Application.objects.filter(pk__in=ids)}


def _proposals() -> QuerySet[MailProposal]:
    return MailProposal.objects.select_related("message", "message__reading")


@router.get("/proposals", response=list[ProposalOut])
@demo_readable
def list_proposals(
    request: HttpRequest, status: Literal["pending", "approved", "dismissed"] = "pending"
) -> list[ProposalOut]:
    """Newest first by the message's date."""
    proposals = list(
        _proposals().filter(status=status).order_by("-message__sent_at", "-pk")[:LISTED]
    )
    applications = _applications_of(proposals)
    return [_out(proposal, applications) for proposal in proposals]


@router.get("/proposals/{int:proposal_id}", response=ProposalDetail)
@demo_readable
def get_proposal(request: HttpRequest, proposal_id: int) -> ProposalDetail:
    proposal = get_object_or_404(_proposals(), pk=proposal_id)
    out = _out(proposal, _applications_of([proposal]))
    return ProposalDetail(
        **out.model_dump(), text=proposal.message.text, truncated=proposal.message.truncated
    )


@router.get("/counts", response=InboxCounts)
@demo_readable
def counts(request: HttpRequest) -> InboxCounts:
    unread = MailMessage.objects.filter(proposal__isnull=True).filter(
        Q(reading__isnull=True) | ~Q(reading__status=ReadingStatus.READ)
    )
    return InboxCounts(
        pending=MailProposal.objects.filter(status=ProposalStatus.PENDING).count(),
        unread=unread.count(),
    )


Name = Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)]


class ApproveIn(Schema):
    # The application the email is about. Empty: the one linked, or a new card with `create`.
    application_id: int | None = None
    create: bool = False
    # False: attach the email and change nothing on the application.
    apply_change: bool = True
    # The interview's date, as you know it. Never taken from the email without you.
    interview_on: date | None = None
    # For a new card; the reading's company and role when empty.
    company_name: Name = ""
    role_title: Name = ""


@router.post("/proposals/{int:proposal_id}/approve", response=ProposalOut)
@demo_denied
def approve(request: HttpRequest, proposal_id: int, payload: ApproveIn) -> ProposalOut:
    proposal = get_object_or_404(_proposals(), pk=proposal_id)
    try:
        proposing.approve(
            proposal,
            proposing.Decision(
                application_id=payload.application_id,
                create=payload.create,
                apply_change=payload.apply_change,
                interview_on=payload.interview_on,
                company_name=payload.company_name,
                role_title=payload.role_title,
            ),
        )
    except proposing.ProposalConflict as error:
        raise HttpError(409, str(error)) from error
    return _out(proposal, _applications_of([proposal]))


@router.post("/proposals/{int:proposal_id}/dismiss", response=ProposalOut)
@demo_denied
def dismiss(request: HttpRequest, proposal_id: int) -> ProposalOut:
    proposal = get_object_or_404(_proposals(), pk=proposal_id)
    try:
        proposing.dismiss(proposal)
    except proposing.ProposalConflict as error:
        raise HttpError(409, str(error)) from error
    return _out(proposal, _applications_of([proposal]))
