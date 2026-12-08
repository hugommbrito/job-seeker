"""Canary data for the isolation suite.

A canary is a unique string planted in one tenant's rows. If it ever shows up in a response to
somebody else, isolation is broken, whatever the cause.

Every tenant model must register a seeder here. The suite fails when one is missing, so a new
per-user table cannot be added without also being covered by the isolation checks.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Callable, Iterable
from datetime import date

from django.utils import timezone

from apps.accounts.models import User
from apps.applications.models import Application, ApplicationEvent, Contact, EventKind
from apps.companies.models import Company
from apps.cv.models import (
    AnalysisStatus,
    Answer,
    ApplicationFacts,
    ApplicationForm,
    BuildStatus,
    CoverLetter,
    CvBuild,
    CvDetails,
    CvLine,
    FormQuestion,
    PostingAnalysis,
)
from apps.documents.models import Document, DocumentBlob
from apps.documents.store import document_store
from apps.experience.models import (
    AuditMark,
    EvidenceLevel,
    ExperienceBullet,
    ExperienceImport,
    ExperienceRole,
    ImportStatus,
)
from apps.llm.models import CallOutcome, LlmCall
from apps.mail.models import (
    FetchOutcome,
    MailAccount,
    MailKind,
    MailMessage,
    MailMessageBlob,
    MailProposal,
    MailReading,
    MailSender,
    ReadingStatus,
)
from apps.notifications.models import (
    ChannelKind,
    Delivery,
    Notification,
    NotificationChannel,
)
from apps.postings.extraction import CaptureExtraction, verify
from apps.postings.models import CaptureSource, JobPosting, UserPosting
from apps.profiles.models import Profile, SavedSearch, SearchMatch, Track, Unfollowed, Watch
from apps.ranking.models import GoldenLabel, HiddenCompany, NeedsReview, PostingScore
from apps.tenancy.context import tenant_context
from apps.tenancy.models import TenantModel

Seeder = Callable[[User, str], None]

SEEDERS: dict[type[TenantModel], Seeder] = {}


def seeds(model: type[TenantModel]) -> Callable[[Seeder], Seeder]:
    def register(seeder: Seeder) -> Seeder:
        SEEDERS[model] = seeder
        return seeder

    return register


@seeds(Profile)
def _profile(user: User, canary: str) -> None:
    Profile.objects.create(user=user, timezone=canary, home_label=canary)


@seeds(Track)
def _tracks(user: User, canary: str) -> None:
    Track.objects.create(name=canary, target_titles=[canary], summary=canary)


def _application(name: str) -> Application:
    return Application.objects.create(
        company_name=name, role_title=name, last_activity_at=date(2026, 1, 5)
    )


@seeds(Application)
def _applications(user: User, canary: str) -> None:
    application = _application(canary)
    application.notes = canary
    application.posting_snapshot = {"description": canary}
    application.save()


@seeds(ApplicationEvent)
def _application_events(user: User, canary: str) -> None:
    ApplicationEvent.objects.create(
        application=_application("parent of an event"),
        kind=EventKind.NOTE,
        occurred_on=date(2026, 1, 5),
        text=canary,
    )


@seeds(Contact)
def _contacts(user: User, canary: str) -> None:
    Contact.objects.create(
        application=_application("parent of a contact"), name=canary, notes=canary
    )


def _document(name: str, content: str) -> Document:
    document = Document.objects.create(
        application=_application("parent of a document"),
        filename=f"{name}.txt",
        content_type="text/plain",
        size=len(content),
        sha256="0" * 64,
    )
    document_store().save(document, content.encode())
    return document


@seeds(PostingAnalysis)
def _posting_analyses(user: User, canary: str) -> None:
    PostingAnalysis.objects.create(
        application=_application("parent of an analysis"),
        status=AnalysisStatus.READY,
        language="en",
        extraction={
            "requirements": [
                {
                    "id": "r1",
                    "quote": canary,
                    "importance": "must",
                    "category": "skill",
                    "hands_on": True,
                }
            ],
            "stack": [canary],
        },
        verdicts={
            "requirements": [
                {"requirement_id": "r1", "verdict": "missing", "bullet_ids": [], "quote": canary}
                | {"flags": []}
            ],
            "seniority": "unknown",
            "seniority_quote": "",
        },
    )


@seeds(CoverLetter)
def _cover_letters(user: User, canary: str) -> None:
    CoverLetter.objects.create(
        application=_application("parent of a cover letter"),
        status=BuildStatus.REVIEW,
        header={"name": canary},
        body=canary,
        flags=[{"sentence": canary, "problems": ["name_not_in_sources"]}],
        sources=[{"id": 1, "text": canary, "evidence_level": "led", "skills": [], "metrics": []}],
        context={"company": canary, "role": canary, "answers": [canary]},
    )


@seeds(Answer)
def _answers(user: User, canary: str) -> None:
    Answer.objects.create(question=canary, text=canary)


def _application_form(canary: str = "") -> ApplicationForm:
    return ApplicationForm.objects.create(
        application=_application("parent of a form"),
        paste=canary,
        dropped=[canary],
        sources=[{"id": 1, "text": canary, "evidence_level": "led", "skills": [], "metrics": []}],
        context={"company": canary, "role": canary, "person": [canary], "answers": []},
    )


@seeds(ApplicationForm)
def _application_forms(user: User, canary: str) -> None:
    _application_form(canary)


@seeds(FormQuestion)
def _form_questions(user: User, canary: str) -> None:
    FormQuestion.objects.create(
        form=_application_form(),
        label=canary,
        hint=canary,
        options=[canary],
        answer=canary,
        answer_from="person",
        note=canary,
        flags=[{"sentence": canary, "problems": ["name_not_in_sources"]}],
    )


@seeds(ApplicationFacts)
def _application_facts(user: User, canary: str) -> None:
    ApplicationFacts.objects.create(data={"residence": canary, "start": canary})


@seeds(MailAccount)
def _mail_accounts(user: User, canary: str) -> None:
    MailAccount.objects.create(
        provider="gmail",
        address=f"{canary}@example.test",
        sealed_credential=canary.encode(),
        folders=[canary],
        last_error=canary[:32],
    )


def _mail_message(canary: str) -> MailMessage:
    return MailMessage.objects.create(
        folder=canary[:100],
        uidvalidity=1,
        uid=1,
        message_key=canary,
        from_address=f"{canary}@example.test",
        from_name=canary,
        subject=canary,
        admitted_by=canary,
        admitted_because="ats",
        authentication={"by": canary},
        text=canary,
        size=1,
        outcome=FetchOutcome.STORED,
    )


@seeds(MailMessage)
def _mail_messages(user: User, canary: str) -> None:
    _mail_message(canary)


@seeds(MailMessageBlob)
def _mail_message_blobs(user: User, canary: str) -> None:
    MailMessageBlob.objects.create(message=_mail_message(f"{canary}-raw"), raw=canary.encode())


@seeds(MailReading)
def _mail_readings(user: User, canary: str) -> None:
    MailReading.objects.create(
        message=_mail_message(f"{canary}-read"),
        status=ReadingStatus.READ,
        kind=MailKind.REJECTION,
        kind_quote=canary,
        company=canary,
        company_quote=canary,
        role=canary,
        role_quote=canary,
        dates=[{"date": "2026-01-05", "quote": canary}],
        issues=[canary],
    )


@seeds(MailProposal)
def _mail_proposals(user: User, canary: str) -> None:
    application = _application(canary)
    MailProposal.objects.create(
        message=_mail_message(f"{canary}-proposed"),
        link="matched",
        application=application,
        candidates=[{"application_id": application.pk, "score": 1.0, "why": [canary]}],
        result={"note": canary},
    )


@seeds(CvDetails)
def _cv_details(user: User, canary: str) -> None:
    CvDetails.objects.create(data={"name": canary, "summary": canary})


def _cv_build(name: str, canary: str = "") -> CvBuild:
    return CvBuild.objects.create(
        application=_application(name),
        status=BuildStatus.REVIEW,
        header={"name": canary or name},
        roles=[
            {
                "id": 1,
                "kind": "work",
                "title": canary or name,
                "organisation": canary or name,
                "location": "",
                "started": "",
                "ended": "",
                "is_current": False,
            }
        ],
        stack=[canary] if canary else [],
    )


@seeds(CvBuild)
def _cv_builds(user: User, canary: str) -> None:
    _cv_build("parent of a cv build", canary)


@seeds(CvLine)
def _cv_lines(user: User, canary: str) -> None:
    CvLine.objects.create(
        build=_cv_build("parent of a cv line"),
        role_id=1,
        sources=[
            {"id": 1, "text": canary, "evidence_level": "hands_on", "skills": [], "metrics": []}
        ],
        evidence_level="hands_on",
        proposed=canary,
        problems=["name_not_in_sources"],
    )


@seeds(Document)
def _documents(user: User, canary: str) -> None:
    _document(canary, "a document")


@seeds(DocumentBlob)
def _document_blobs(user: User, canary: str) -> None:
    # The file's bytes, which only the download route serves.
    _document("a-document", canary)


@seeds(LlmCall)
def _llm_calls(user: User, canary: str) -> None:
    LlmCall.objects.create(
        task="extractor",
        entity_type="capture",
        entity_id=1,
        prompt_version="v1",
        input_hash="0" * 64,
        outcome=CallOutcome.OK,
        response={"title": canary},
    )


@seeds(UserPosting)
def _captures(user: User, canary: str) -> None:
    quoted = {"title": canary, "title_quote": canary}
    empty = dict.fromkeys(CaptureExtraction.model_fields)
    reading = CaptureExtraction.model_validate(
        {
            **empty,
            **{name: "" for name in empty if name.endswith("_quote")},
            **dict.fromkeys(
                (
                    "workplace_type",
                    "employment_type",
                    "salary_period",
                    "ai_screening",
                    "existing_vacancy",
                ),
                "unknown",
            ),
            "language": "en",
            **quoted,
        }
    )
    UserPosting.objects.create(
        source=CaptureSource.PASTE,
        title=canary,
        description_text=canary,
        extraction=verify(reading, canary),
    )


@seeds(ExperienceRole)
def _experience_roles(user: User, canary: str) -> None:
    ExperienceRole.objects.create(title=canary, organisation=canary, summary=canary)


@seeds(ExperienceBullet)
def _experience_bullets(user: User, canary: str) -> None:
    role = ExperienceRole.objects.create(title="parent of a bullet", organisation="a company")
    ExperienceBullet.objects.create(
        role=role,
        text=canary,
        metrics=[canary],
        skills=[canary],
        evidence_level=EvidenceLevel.HANDS_ON,
    )


@seeds(ExperienceImport)
def _experience_imports(user: User, canary: str) -> None:
    ExperienceImport.objects.create(
        filename=f"{canary}.pdf",
        content=canary.encode(),
        text=canary,
        status=ImportStatus.PROPOSED,
        proposal={
            "roles": [
                {
                    "kind": "work",
                    "title": canary,
                    "organisation": canary,
                    "location": "",
                    "started": "",
                    "ended": "",
                    "is_current": False,
                    "issues": [],
                    "bullets": [
                        {
                            "text": canary,
                            "evidence_level": None,
                            "skills": [],
                            "metrics": [],
                            "verbatim": True,
                        }
                    ],
                }
            ]
        },
    )


@seeds(AuditMark)
def _audit_marks(user: User, canary: str) -> None:
    AuditMark.objects.create(key=canary)


@seeds(SavedSearch)
def _saved_searches(user: User, canary: str) -> None:
    SavedSearch.objects.create(name=canary, what=canary, where=canary[:100])


@seeds(SearchMatch)
def _search_matches(user: User, canary: str) -> None:
    # The posting is shared; what the person searched for to find it is theirs.
    posting, _ = JobPosting.objects.get_or_create(
        source="adzuna",
        source_id="shared-by-every-tenant",
        defaults={
            "title": "A posting in the shared catalog",
            "first_seen_at": timezone.now(),
            "last_seen_at": timezone.now(),
        },
    )
    search = SavedSearch.objects.create(name="parent of a match", what="anything")
    SearchMatch.objects.create(
        saved_search=search,
        posting=posting,
        query=canary,
        first_matched_at=timezone.now(),
        last_matched_at=timezone.now(),
    )


@seeds(Watch)
def _watches(user: User, canary: str) -> None:
    # The company is shared; that this person follows it, and why, is theirs.
    company, _ = Company.objects.get_or_create(name="A company in the shared catalog")
    Watch.objects.create(company=company, note=canary, suggested_quote=canary)


@seeds(Unfollowed)
def _unfollowed(user: User, canary: str) -> None:
    # The company is shared; that this person stopped following it is theirs.
    company, _ = Company.objects.get_or_create(name="A company someone stopped following")
    Unfollowed.objects.create(company=company, name_key=canary)


@seeds(PostingScore)
def _posting_scores(user: User, canary: str) -> None:
    # The posting is shared; what one person's ranking made of it is theirs.
    posting, _ = JobPosting.objects.get_or_create(
        source="greenhouse",
        source_id="scored-by-every-tenant",
        defaults={
            "title": "A posting in the shared catalog",
            "first_seen_at": timezone.now(),
            "last_seen_at": timezone.now(),
        },
    )
    PostingScore.objects.create(
        posting=posting,
        risks=[canary],
        eliminations=[{"reason": canary}],
        verdicts={"requirements": [{"quote": canary}]},
    )


@seeds(NeedsReview)
def _needs_review(user: User, canary: str) -> None:
    posting, _ = JobPosting.objects.get_or_create(
        source="greenhouse",
        source_id="reviewed-by-every-tenant",
        defaults={
            "title": "A posting in the shared catalog",
            "first_seen_at": timezone.now(),
            "last_seen_at": timezone.now(),
        },
    )
    NeedsReview.objects.create(posting=posting, kind="office_unknown", detail=canary)


@seeds(HiddenCompany)
def _hidden_companies(user: User, canary: str) -> None:
    HiddenCompany.objects.create(name=canary, name_key=canary)


@seeds(GoldenLabel)
def _golden_labels(user: User, canary: str) -> None:
    posting, _ = JobPosting.objects.get_or_create(
        source="greenhouse",
        source_id="labelled-by-every-tenant",
        defaults={
            "title": "A posting in the shared catalog",
            "first_seen_at": timezone.now(),
            "last_seen_at": timezone.now(),
        },
    )
    GoldenLabel.objects.create(posting=posting, fit=3, stratum="judged", note=canary)


def _channel() -> NotificationChannel:
    channel, _ = NotificationChannel.objects.get_or_create(
        kind=ChannelKind.TELEGRAM, defaults={"config": {"chat_id": 1}}
    )
    return channel


@seeds(NotificationChannel)
def _channels(user: User, canary: str) -> None:
    channel = _channel()
    channel.config = {"chat_id": 1, "note": canary}
    channel.save()


@seeds(Notification)
def _notifications(user: User, canary: str) -> None:
    Notification.objects.create(kind="test", dedupe_key=canary, title=canary, body=canary)


@seeds(Delivery)
def _deliveries(user: User, canary: str) -> None:
    notification = Notification.objects.create(kind="test", dedupe_key=f"d-{canary}", title="t")
    Delivery.objects.create(notification=notification, channel=_channel(), last_error=canary)


def planted_ids(users: Iterable[User]) -> dict[str, list[int]]:
    """The id of every tenant row the given users can see, by model name, for the route crawl."""
    ids: dict[str, list[int]] = defaultdict(list)
    for user in users:
        with tenant_context(user.pk):
            for model in SEEDERS:
                ids[model.__name__] += list(model.objects.values_list("pk", flat=True))
    return dict(ids)


def plant(user: User) -> list[str]:
    """Give the user one row in every tenant table and return the canaries written."""
    canaries = []
    with tenant_context(user.pk):
        for seeder in SEEDERS.values():
            canary = f"canary-{uuid.uuid4().hex}"
            seeder(user, canary)
            canaries.append(canary)
    return canaries


@seeds(MailSender)
def _mail_senders(user: User, canary: str) -> None:
    MailSender.objects.create(
        value=f"{canary}.example.test", status="suggested", subjects=[canary], matched=1
    )
