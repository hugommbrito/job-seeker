"""The experience bank's API: roles, the bullets under each, and reading a document into it.

Reads are open to the demo account, whose bank is synthetic; every write is denied to it.
Isolation is row-level security's job: another user's role or bullet is simply not found.

An import only ever produces a proposal. The api stores the document and queues the reading;
the worker reads it and asks the model; and nothing reaches the bank until the person sends
back, from the review screen, the roles and bullets they decided to keep.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Collection
from datetime import datetime
from pathlib import PurePosixPath
from typing import Annotated, Any, Literal, Self

import pydantic
from django.conf import settings
from django.db import transaction
from django.http import HttpRequest
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja import Field, File, Form, Router, Schema, Status, UploadedFile
from ninja.errors import HttpError, ValidationError
from pydantic import StringConstraints, model_validator

from apps.accounts.demo import demo_denied, demo_readable
from apps.documents.uploads import UploadRefused, inspect
from apps.experience import audit, bank
from apps.experience.bank import (
    BulletFields,
    BulletText,
    Metric,
    PartialDate,
    RoleFields,
    RoleText,
    Tag,
)
from apps.experience.importing import MAX_BULLETS_PER_ROLE, MAX_ROLES, ReviewedProposal
from apps.experience.models import (
    AuditMark,
    EvidenceLevel,
    ExperienceBullet,
    ExperienceImport,
    ExperienceRole,
    ImportKind,
    ImportStatus,
    RoleKind,
)
from apps.experience.reading import ACCEPTED_SUFFIXES, Unreadable, checked
from apps.experience.tasks import read_import
from apps.profiles.models import Track
from apps.tenancy.context import current_user_id

logger = logging.getLogger(__name__)

router = Router(tags=["experience"])


class RolePatch(Schema):
    kind: RoleKind | None = None
    title: RoleText | None = None
    organisation: RoleText | None = None
    location: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)] | None = None
    started: PartialDate | None = None
    ended: PartialDate | None = None
    is_current: bool | None = None
    summary: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)] | None = None


class BulletPatch(Schema):
    text: BulletText | None = None
    evidence_level: EvidenceLevel | None = None
    metrics: Annotated[list[Metric], Field(max_length=10)] | None = None
    skills: Annotated[list[Tag], Field(max_length=30)] | None = None
    track_ids: Annotated[list[int], Field(max_length=20)] | None = None
    # Where the bullet sits within its role, from 0; the others move to make room.
    position: Annotated[int, Field(ge=0, le=1000)] | None = None


class BulletOut(Schema):
    id: int
    role_id: int
    text: str
    evidence_level: EvidenceLevel
    metrics: list[str]
    skills: list[str]
    track_ids: list[int]
    position: int
    created_at: datetime
    updated_at: datetime


class RoleOut(Schema):
    id: int
    kind: RoleKind
    title: str
    organisation: str
    location: str
    started: str
    ended: str
    is_current: bool
    summary: str
    bullets: list[BulletOut]
    created_at: datetime
    updated_at: datetime


def _bullet_out(bullet: ExperienceBullet, tracks: Collection[int]) -> BulletOut:
    """``tracks`` is every track the user has now: a link to a removed track is not shown."""
    return BulletOut(
        id=bullet.pk,
        role_id=bullet.role_id,
        text=bullet.text,
        evidence_level=EvidenceLevel(bullet.evidence_level),
        metrics=bullet.metrics,
        skills=bullet.skills,
        track_ids=[track_id for track_id in bullet.track_ids if track_id in tracks],
        position=bullet.position,
        created_at=bullet.created_at,
        updated_at=bullet.updated_at,
    )


def _tracks() -> frozenset[int]:
    return frozenset(Track.objects.values_list("pk", flat=True))


def _role_out(role: ExperienceRole, bullets: list[BulletOut]) -> RoleOut:
    return RoleOut(
        id=role.pk,
        kind=RoleKind(role.kind),
        title=role.title,
        organisation=role.organisation,
        location=role.location,
        started=role.started,
        ended=role.ended,
        is_current=role.is_current,
        summary=role.summary,
        bullets=bullets,
        created_at=role.created_at,
        updated_at=role.updated_at,
    )


def _merged[ShapeT: pydantic.BaseModel](
    shape: type[ShapeT], current: ShapeT, changes: dict[str, Any]
) -> ShapeT:
    """The stored fields with the changes over them, checked as a whole.

    A rule that spans fields (an end date before the start) can only be judged on the result,
    so a partial update is validated like a full one.
    """
    # An explicit null is "no change", as it is everywhere else in this API.
    stated = {name: value for name, value in changes.items() if value is not None}
    try:
        return shape.model_validate({**current.model_dump(), **stated})
    except pydantic.ValidationError as error:
        raise ValidationError(
            [{"loc": ("body", *item["loc"]), "msg": item["msg"]} for item in error.errors()]
        ) from error


@router.get("/roles", response=list[RoleOut])
@demo_readable
def list_roles(request: HttpRequest) -> list[RoleOut]:
    # Three queries whatever the size of the bank. Current roles first, then the latest start;
    # a role with no start date sorts last.
    roles = list(ExperienceRole.objects.order_by("-is_current", "-started", "-id"))
    tracks = _tracks()
    bullets: dict[int, list[BulletOut]] = defaultdict(list)
    for bullet in ExperienceBullet.objects.order_by("position", "id"):
        bullets[bullet.role_id].append(_bullet_out(bullet, tracks))
    return [_role_out(role, bullets[role.pk]) for role in roles]


@router.post("/roles", response={201: RoleOut})
@demo_denied
def create_role(request: HttpRequest, payload: RoleFields) -> Status[RoleOut]:
    return Status(201, _role_out(bank.create_role(payload), []))


@router.patch("/roles/{int:role_id}", response=RoleOut)
@demo_denied
def update_role(request: HttpRequest, role_id: int, payload: RolePatch) -> RoleOut:
    role = get_object_or_404(ExperienceRole, pk=role_id)
    fields = _merged(RoleFields, bank.role_fields(role), payload.model_dump(exclude_unset=True))
    bank.update_role(role, fields)
    tracks = _tracks()
    return _role_out(
        role, [_bullet_out(bullet, tracks) for bullet in role.bullets.order_by("position", "id")]
    )


@router.delete("/roles/{int:role_id}", response={204: None})
@demo_denied
def delete_role(request: HttpRequest, role_id: int) -> Status[None]:
    get_object_or_404(ExperienceRole, pk=role_id).delete()
    return Status(204, None)


@router.post("/roles/{int:role_id}/bullets", response={201: BulletOut})
@demo_denied
def add_bullet(request: HttpRequest, role_id: int, payload: BulletFields) -> Status[BulletOut]:
    role = get_object_or_404(ExperienceRole, pk=role_id)
    try:
        bullet = bank.add_bullet(role, payload)
    except bank.UnknownTrack as error:
        raise HttpError(422, "One of the tracks does not exist.") from error
    return Status(201, _bullet_out(bullet, _tracks()))


@router.patch("/bullets/{int:bullet_id}", response=BulletOut)
@demo_denied
def update_bullet(request: HttpRequest, bullet_id: int, payload: BulletPatch) -> BulletOut:
    bullet = get_object_or_404(ExperienceBullet, pk=bullet_id)
    changes = payload.model_dump(exclude_unset=True)
    position = changes.pop("position", None)
    if changes:
        fields = _merged(BulletFields, bank.bullet_fields(bullet), changes)
        try:
            bank.update_bullet(bullet, fields)
        except bank.UnknownTrack as error:
            raise HttpError(422, "One of the tracks does not exist.") from error
    if position is not None:
        bank.move_bullet(bullet, position)
        bullet.refresh_from_db()
    return _bullet_out(bullet, _tracks())


@router.delete("/bullets/{int:bullet_id}", response={204: None})
@demo_denied
def delete_bullet(request: HttpRequest, bullet_id: int) -> Status[None]:
    get_object_or_404(ExperienceBullet, pk=bullet_id).delete()
    return Status(204, None)


# --- Reading a document into the bank

# Documents one person may have being read at once. Each is a model call.
MAX_PENDING_IMPORTS = 3

_UNREADABLE = {
    "no_text": "There is too little text here to read. A scanned document has none: paste it.",
    "too_long": "That is longer than a CV or a profile export. Paste the part about your work.",
    "damaged": "The file could not be opened.",
    "encrypted": "The file is protected by a password.",
}


class BankImportSummary(Schema):
    id: int
    kind: ImportKind
    filename: str
    status: ImportStatus
    error: str
    created_at: datetime
    saved_at: datetime | None


class BankImportOut(BankImportSummary):
    # What was read from the document: shown beside the proposal, and on its own when there is
    # none, so the person can copy from it.
    text: str
    proposal: ReviewedProposal | None

    @staticmethod
    def resolve_proposal(obj: ExperienceImport) -> ReviewedProposal | None:
        # Stored JSON is validated on read. One written under an older shape is skipped, not
        # served broken: the person still has the text and can add roles by hand.
        if not obj.proposal:
            return None
        try:
            return ReviewedProposal.model_validate(obj.proposal)
        except pydantic.ValidationError:
            logger.warning("import %s: stored proposal no longer matches its shape", obj.pk)
            return None


class BankImportItem(Schema):
    """One role the person decided to keep: a new one, or bullets for one already in the bank."""

    role_id: int | None = None
    role: RoleFields | None = None
    bullets: Annotated[list[BulletFields], Field(max_length=MAX_BULLETS_PER_ROLE)] = Field(
        default_factory=list
    )

    @model_validator(mode="after")
    def _one_destination(self) -> Self:
        if (self.role_id is None) == (self.role is None):
            raise ValueError("give either an existing role or a new one")
        return self


class BankImportSaveIn(Schema):
    items: Annotated[list[BankImportItem], Field(min_length=1, max_length=MAX_ROLES)]


def _import(import_id: int) -> ExperienceImport:
    return get_object_or_404(ExperienceImport, pk=import_id)


def _queue_reading(record: ExperienceImport) -> None:
    user_id, import_id = current_user_id(), record.pk
    # After commit, so the worker can see the row; robust, so a broker that is down costs the
    # reading (the sweeper hands the import back as not evaluated), not the request.
    transaction.on_commit(lambda: read_import.delay(user_id, import_id), robust=True)


@router.post("/imports", response={201: BankImportOut})
@demo_denied
def create_import(
    request: HttpRequest,
    kind: Form[ImportKind] = ImportKind.CV,
    text: Form[str] = "",
    file: File[UploadedFile | None] = None,
) -> Status[ExperienceImport]:
    """Take a PDF or text file, or pasted text, and queue it to be read."""
    if (file is None) == (not text.strip()):
        raise HttpError(422, "Upload a document or paste its text, one or the other.")
    if ExperienceImport.objects.filter(status=ImportStatus.PENDING).count() >= MAX_PENDING_IMPORTS:
        raise HttpError(409, "Wait for the documents already being read.")

    record = ExperienceImport(kind=kind)
    if file is None:
        try:
            record.text = checked(text)
        except Unreadable as unreadable:
            raise HttpError(422, _UNREADABLE[unreadable.reason]) from unreadable
    else:
        # Refused before reading it into memory; inspect() checks the size of what was read too.
        if file.size is not None and file.size > settings.DOCUMENT_MAX_BYTES:
            raise HttpError(422, "The file is too large.")
        content = file.read()
        try:
            accepted = inspect(file.name or "", content)
        except UploadRefused as refusal:
            raise HttpError(422, str(refusal)) from refusal
        if PurePosixPath(accepted.filename.lower()).suffix not in ACCEPTED_SUFFIXES:
            raise HttpError(422, "Upload a PDF or a text file, or paste the text.")
        record.filename = accepted.filename
        # Parsed by the worker, not here: it is untrusted bytes and may be slow.
        record.content = content
    record.save()
    _queue_reading(record)
    return Status(201, record)


@router.get("/imports", response=list[BankImportSummary])
@demo_readable
def list_imports(request: HttpRequest) -> list[ExperienceImport]:
    # Without the documents' text or bytes: a list has no use for either.
    return list(ExperienceImport.objects.defer("content", "text", "proposal").order_by("-id")[:20])


@router.get("/imports/{int:import_id}", response=BankImportOut)
@demo_readable
def get_import(request: HttpRequest, import_id: int) -> ExperienceImport:
    return _import(import_id)


@router.post("/imports/{int:import_id}/read", response=BankImportOut)
@demo_denied
def read_again(request: HttpRequest, import_id: int) -> ExperienceImport:
    record = _import(import_id)
    if record.status == ImportStatus.PENDING:
        return record
    if record.status == ImportStatus.SAVED:
        raise HttpError(409, "This document has already been reviewed and saved.")
    if not record.text:
        raise HttpError(409, "Nothing could be read from this document. Upload it again.")
    record.status = ImportStatus.PENDING
    record.error = ""
    record.save(update_fields=["status", "error", "updated_at"])
    _queue_reading(record)
    return record


@router.post("/imports/{int:import_id}/save", response=BankImportOut)
@demo_denied
def save_import(
    request: HttpRequest, import_id: int, payload: BankImportSaveIn
) -> ExperienceImport:
    """Put what the person kept from a proposal into the bank, all of it or none of it."""
    record = _import(import_id)
    if record.status == ImportStatus.SAVED:
        raise HttpError(409, "This document has already been reviewed and saved.")
    if record.status != ImportStatus.PROPOSED:
        raise HttpError(409, "There is no proposal to save for this document.")
    # Its own transaction inside the request's: a refusal part-way through must undo the roles
    # already written, and an HTTP error alone would not roll the request back.
    with transaction.atomic():
        for item in payload.items:
            if item.role is not None:
                role = bank.create_role(item.role)
            else:
                # Row-level security: a role of somebody else's is as absent as one never made.
                existing = (
                    ExperienceRole.objects.filter(pk=item.role_id).first()
                    if item.role_id is not None
                    else None
                )
                if existing is None:
                    raise HttpError(422, "One of the roles does not exist.")
                role = existing
            for bullet in item.bullets:
                try:
                    bank.add_bullet(role, bullet)
                except bank.UnknownTrack as error:
                    raise HttpError(422, "One of the tracks does not exist.") from error
        record.status = ImportStatus.SAVED
        record.saved_at = timezone.now()
        record.save(update_fields=["status", "saved_at", "updated_at"])
    return record


@router.delete("/imports/{int:import_id}", response={204: None})
@demo_denied
def discard_import(request: HttpRequest, import_id: int) -> Status[None]:
    """Remove an import and its text. What was saved from it stays in the bank."""
    _import(import_id).delete()
    return Status(204, None)


# --- The consistency audit


class AuditValueOut(Schema):
    source: str
    value: str


class AuditItemOut(Schema):
    key: str
    field: Literal["title", "started", "ended"]
    organisation: str
    title: str
    values: list[AuditValueOut]
    checked: bool


class AuditOut(Schema):
    # Every source compared, by its label: the bank, then each document read.
    sources: list[str]
    items: list[AuditItemOut]


def _audit() -> AuditOut:
    roles = audit.sources()
    ticked = audit.checked_keys()
    return AuditOut(
        sources=list(dict.fromkeys(role.source.label for role in roles)),
        items=[
            AuditItemOut(
                key=difference.key,
                field=difference.field,
                organisation=difference.organisation,
                title=difference.title,
                values=[
                    AuditValueOut(source=source, value=value) for source, value in difference.values
                ],
                checked=difference.key in ticked,
            )
            for difference in audit.differences(roles)
        ],
    )


@router.get("/audit", response=AuditOut)
@demo_readable
def get_audit(request: HttpRequest) -> AuditOut:
    """Where the bank and the documents read into it disagree on a role's title or dates."""
    return _audit()


class AuditMarkIn(Schema):
    key: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
    checked: bool


@router.post("/audit/marks", response=AuditOut)
@demo_denied
def mark_audit_item(request: HttpRequest, payload: AuditMarkIn) -> AuditOut:
    """Tick a difference off as seen, or take the tick back."""
    if payload.checked:
        if payload.key not in {difference.key for difference in audit.differences()}:
            raise HttpError(404, "That difference is no longer there.")
        AuditMark.objects.get_or_create(key=payload.key)
    else:
        AuditMark.objects.filter(key=payload.key).delete()
    return _audit()
