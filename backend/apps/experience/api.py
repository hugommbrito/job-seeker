"""The experience bank's API: roles, and the bullets under each.

Reads are open to the demo account, whose bank is synthetic; every write is denied to it.
Isolation is row-level security's job: another user's role or bullet is simply not found.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection
from datetime import datetime
from typing import Annotated, Any

import pydantic
from django.http import HttpRequest
from django.shortcuts import get_object_or_404
from ninja import Field, Router, Schema, Status
from ninja.errors import HttpError, ValidationError
from pydantic import StringConstraints

from apps.accounts.demo import demo_denied, demo_readable
from apps.experience import bank
from apps.experience.bank import (
    BulletFields,
    BulletText,
    Metric,
    PartialDate,
    RoleFields,
    RoleText,
    Tag,
)
from apps.experience.models import (
    EvidenceLevel,
    ExperienceBullet,
    ExperienceRole,
    RoleKind,
)
from apps.profiles.models import Track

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
