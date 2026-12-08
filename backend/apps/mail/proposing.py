"""Proposals: what a message would change on the board, and the person's approval of it.

Project rule 4: an email never changes a status without approval. A proposal is made for every
message once its reading is settled; it changes nothing. Approving it writes the change with
the email attached; dismissing it changes nothing either. An invitation sets nothing by itself:
the interview date is entered, or confirmed, by the person when approving (plan, Phase 4).

Every function runs in the person's tenant context.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import date

from django.db import transaction
from django.db.models import Q, QuerySet
from django.utils import timezone

from apps.applications import services as applications
from apps.applications.models import Application, EventKind, Outcome, Stage
from apps.documents.models import Document, DocumentKind
from apps.documents.store import document_store
from apps.documents.uploads import clean_filename
from apps.llm.models import CallOutcome
from apps.mail import linking
from apps.mail.models import (
    MailKind,
    MailMessage,
    MailProposal,
    MailReading,
    ProposalStatus,
    ReadingStatus,
)
from apps.mail.reading import RETRY_AFTER_ATTEMPTS
from apps.mail.senders import Sender, application_senders
from apps.notifications.service import notify
from apps.profiles.clock import user_today, user_zone
from apps.tenancy.context import tenant_context

# The stage each kind of message shows an application has reached.
STAGE_FOR_KIND = {
    MailKind.CONFIRMATION: Stage.CONFIRMED,
    MailKind.AVAILABILITY_REQUEST: Stage.RECRUITER,
    MailKind.INTERVIEW_INVITE: Stage.INTERVIEWS,
    MailKind.TAKE_HOME: Stage.INTERVIEWS,
    MailKind.OFFER: Stage.OFFER,
}
_ORDER = list(Stage.values)


class ProposalConflict(Exception):
    """The proposal cannot be approved as asked; the message says why."""


def target(reading: MailReading | None) -> tuple[str, str]:
    """(stage, outcome) the message's kind asks for; both empty when it asks for nothing."""
    if reading is None or reading.status != ReadingStatus.READ:
        return "", ""
    if reading.kind == MailKind.REJECTION:
        return "", Outcome.REJECTED
    return STAGE_FOR_KIND.get(MailKind(reading.kind), ""), ""


def change_for(application: Application, stage: str, outcome: str) -> dict[str, str]:
    """What approving would do to this application. Never a stage backwards, never anything to
    a closed application: the email is then only attached."""
    if not application.is_open:
        return {}
    if outcome:
        return {"outcome": outcome}
    if stage and _ORDER.index(application.stage) < _ORDER.index(stage):
        return {"stage": stage}
    return {}


def settled() -> QuerySet[MailMessage]:
    """Messages whose reading will not change any more, and that have no proposal yet."""
    final = Q(reading__status__in=[ReadingStatus.READ, ReadingStatus.SKIPPED]) | Q(
        reading__status=ReadingStatus.NOT_EVALUATED,
        reading__attempts__gte=RETRY_AFTER_ATTEMPTS,
    ) & ~Q(
        reading__not_evaluated__in=[
            CallOutcome.UNAVAILABLE,
            CallOutcome.OVER_BUDGET,
            CallOutcome.DENIED,
        ]
    )
    return MailMessage.objects.filter(final, proposal__isnull=True).select_related(
        "reading", "account"
    )


def _auth_line(message: MailMessage) -> str:
    auth = message.authentication or {}
    if not auth.get("by"):
        return "Your provider recorded no signature check for it."
    return f"Checked by your provider: DKIM {auth.get('dkim') or 'none'}, DMARC " + (
        f"{auth.get('dmarc') or 'none'}."
    )


def _announce(proposal: MailProposal, message: MailMessage, reading: MailReading | None) -> None:
    """One notification per proposal that asks for something, once the look back is over;
    what the look back found is announced once, in a summary."""
    account = message.account
    if account is None or account.backfill_done_at is None:
        return
    if message.fetched_at <= account.backfill_done_at:
        return
    # A message read as "other" waits in the inbox without a word: alerts and newsletters from
    # a job board would otherwise ring several times a day.
    if reading is None or reading.status != ReadingStatus.READ or reading.kind == MailKind.OTHER:
        return
    who = reading.company or message.from_name or message.from_address.rpartition("@")[2]
    lines = [f"About: {reading.role}." if reading.role else "", _auth_line(message)]
    notify(
        kind="mail_proposal",
        dedupe_key=f"mail-proposal-{proposal.pk}",
        title=f"{MailKind(reading.kind).label}: {who}",
        body="\n".join(line for line in lines if line),
        link=f"/inbox/{proposal.pk}",
        application=proposal.application,
    )


def _announce_look_back() -> None:
    for message in (
        MailMessage.objects.filter(account__backfill_done_at__isnull=False)
        .values("account_id")
        .distinct()
    ):
        account_id = message["account_id"]
        waiting = MailProposal.objects.filter(
            status=ProposalStatus.PENDING, message__account_id=account_id
        ).count()
        if waiting:
            notify(
                kind="mail_look_back",
                dedupe_key=f"mail-look-back-{account_id}",
                title="Your mailbox's last 90 days are read",
                body=f"{waiting} proposals are waiting for you in the inbox.",
                link="/inbox",
            )


def propose(message: MailMessage, by_application: dict[int, list[Sender]]) -> MailProposal:
    reading = getattr(message, "reading", None)
    found = linking.candidates(message, reading, by_application)
    link, application_id = linking.decide(found)
    stage, outcome = target(reading)
    proposal = MailProposal.objects.create(
        message=message,
        link=link,
        application_id=application_id,
        candidates=[candidate.as_json() for candidate in found],
        target_stage=stage,
        target_outcome=outcome,
    )
    _announce(proposal, message, reading)
    return proposal


def propose_settled() -> int:
    """Make a proposal for every settled message that has none. Returns how many."""
    messages = list(settled())
    if not messages:
        return 0
    by_application = application_senders()
    for message in messages:
        propose(message, by_application)
    _announce_look_back()
    return len(messages)


def propose_for(user_id: int) -> int:
    """Outside a tenant context: the same, for one person."""
    with tenant_context(user_id):
        return propose_settled()


# --- The person's decision


@dataclass(frozen=True)
class Decision:
    # The application it is about; None with ``create`` for a new card, or to use the linked one.
    application_id: int | None = None
    create: bool = False
    # False: attach the email and change nothing.
    apply_change: bool = True
    # Set only by the person: the interview's date, which starts the 45-day clock.
    interview_on: date | None = None
    company_name: str = ""
    role_title: str = ""


def _day_of(message: MailMessage) -> date:
    if message.sent_at is None:
        return user_today()
    return timezone.localtime(message.sent_at, user_zone()).date()


def _attach(application: Application, message: MailMessage) -> int | None:
    blob = getattr(message, "blob", None)
    if blob is None:
        return None
    content = bytes(blob.raw)
    stem = clean_filename(message.subject or "email")[:140]
    document = Document.objects.create(
        application=application,
        kind=DocumentKind.EMAIL,
        filename=f"{stem}.eml",
        content_type="message/rfc822",
        size=len(content),
        sha256=hashlib.sha256(content).hexdigest(),
    )
    document_store().save(document, content)
    return document.pk


def _new_application(proposal: MailProposal, decision: Decision) -> Application:
    message, reading = proposal.message, getattr(proposal.message, "reading", None)
    company = decision.company_name.strip() or (reading.company if reading else "")
    role = decision.role_title.strip() or (reading.role if reading else "")
    if not company or not role:
        raise ProposalConflict("A new card needs the company and the role.")
    day = _day_of(message)
    stage = proposal.target_stage or Stage.APPLIED
    return applications.create_application(
        applications.NewApplication(
            company_name=company[:200],
            role_title=role[:300],
            stage=stage,
            outcome=proposal.target_outcome if decision.apply_change else "",
            # Applied at the latest when the employer wrote back.
            applied_at=day,
            closed_on=day,
            source="email",
        )
    )


def approve(proposal: MailProposal, decision: Decision) -> MailProposal:
    """Write the change with the email attached. In one transaction: all of it or none."""
    if proposal.status != ProposalStatus.PENDING:
        raise ProposalConflict("This proposal has already been decided.")
    message = proposal.message
    with transaction.atomic():
        created = decision.create
        if created:
            application = _new_application(proposal, decision)
        else:
            chosen = decision.application_id or proposal.application_id
            if chosen is None:
                raise ProposalConflict("Pick the application this email is about.")
            found = Application.objects.filter(pk=chosen).first()
            if found is None:
                raise ProposalConflict("That application does not exist.")
            application = found
        done: dict[str, object] = {"application_id": application.pk, "created": created}
        if not created and decision.apply_change:
            change = change_for(application, proposal.target_stage, proposal.target_outcome)
            if "stage" in change:
                applications.move_to_stage(
                    application, change["stage"], via="email", proposal_id=proposal.pk
                )
            if "outcome" in change:
                applications.close(
                    application,
                    change["outcome"],
                    on=_day_of(message),
                    via="email",
                    proposal_id=proposal.pk,
                )
            done.update(change)
        if decision.interview_on is not None:
            applications.add_event(
                application,
                EventKind.INTERVIEW,
                decision.interview_on,
                text="From an email.",
                proposal_id=proposal.pk,
            )
            done["interview_on"] = decision.interview_on.isoformat()
        done["document_id"] = _attach(application, message)
        proposal.application = application
        proposal.status = ProposalStatus.APPROVED
        proposal.decided_at = timezone.now()
        proposal.result = done
        proposal.save(update_fields=["application", "status", "decided_at", "result"])
    return proposal


def dismiss(proposal: MailProposal) -> MailProposal:
    if proposal.status != ProposalStatus.PENDING:
        raise ProposalConflict("This proposal has already been decided.")
    proposal.status = ProposalStatus.DISMISSED
    proposal.decided_at = timezone.now()
    proposal.save(update_fields=["status", "decided_at"])
    return proposal
