"""Writing to the experience bank: the shapes a role and a bullet must have, and the operations.

One definition for everything that writes here: the API, the demo persona, and the review of an
imported document. Every function runs inside the user's tenant context.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Annotated, Self

import pydantic
from django.db import transaction
from django.db.models import Max
from pydantic import Field, StringConstraints

from apps.experience.models import (
    PARTIAL_DATE,
    EvidenceLevel,
    ExperienceBullet,
    ExperienceRole,
    RoleKind,
)
from apps.profiles.models import Track

PartialDate = Annotated[
    str, StringConstraints(strip_whitespace=True, pattern=f"({PARTIAL_DATE})|(^$)")
]
Tag = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
Metric = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
RoleText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
BulletText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


class UnknownTrack(ValueError):
    """A bullet was linked to a track that is not one of the user's."""


class Strict(pydantic.BaseModel):
    model_config = pydantic.ConfigDict(extra="forbid")


def _months(value: str, *, missing_month: int) -> int:
    """A partial date as a month count, reading a bare year as its first or last month."""
    year, _, month = value.partition("-")
    return int(year) * 12 + (int(month) if month else missing_month)


class RoleFields(Strict):
    kind: RoleKind = RoleKind.WORK
    title: RoleText
    organisation: RoleText
    location: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)] = ""
    started: PartialDate = ""
    ended: PartialDate = ""
    is_current: bool = False
    summary: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)] = ""

    @pydantic.model_validator(mode="after")
    def _dates_agree(self) -> Self:
        if self.is_current and self.ended:
            raise ValueError("a current role has no end date")
        # Only what is certainly wrong: "2021" to "2021-03" may be right, so the bare year is
        # read as generously as it can be.
        if (
            self.started
            and self.ended
            and (_months(self.ended, missing_month=12) < _months(self.started, missing_month=1))
        ):
            raise ValueError("the end date is before the start date")
        return self


class BulletFields(Strict):
    text: BulletText
    # No default: how the person was involved is theirs to state, never assumed.
    evidence_level: EvidenceLevel
    metrics: Annotated[list[Metric], Field(max_length=10)] = Field(default_factory=list)
    skills: Annotated[list[Tag], Field(max_length=30)] = Field(default_factory=list)
    track_ids: Annotated[list[int], Field(max_length=20)] = Field(default_factory=list)


def distinct(values: Iterable[str]) -> list[str]:
    """Drop repeats whatever their capitals, keeping the first spelling and the order."""
    seen: set[str] = set()
    kept = []
    for value in values:
        key = " ".join(value.split()).casefold()
        if key and key not in seen:
            seen.add(key)
            kept.append(" ".join(value.split()))
    return kept


def _apply_role(role: ExperienceRole, fields: RoleFields) -> None:
    role.kind = fields.kind
    role.title = fields.title
    role.organisation = fields.organisation
    role.location = fields.location
    role.started = fields.started
    role.ended = fields.ended
    role.is_current = fields.is_current
    role.summary = fields.summary


def create_role(fields: RoleFields) -> ExperienceRole:
    role = ExperienceRole()
    _apply_role(role, fields)
    role.save()
    return role


def update_role(role: ExperienceRole, fields: RoleFields) -> ExperienceRole:
    _apply_role(role, fields)
    role.save()
    return role


def role_fields(role: ExperienceRole) -> RoleFields:
    return RoleFields(
        kind=RoleKind(role.kind),
        title=role.title,
        organisation=role.organisation,
        location=role.location,
        started=role.started,
        ended=role.ended,
        is_current=role.is_current,
        summary=role.summary,
    )


def known_tracks(track_ids: Iterable[int]) -> list[int]:
    """Which of these ids are tracks the user has now, in order.

    Row-level security shows only the user's own tracks, so another user's id is unknown here,
    and so is the id of a track that was removed after a bullet was linked to it.
    """
    wanted = set(track_ids)
    if not wanted:
        return []
    return sorted(Track.objects.filter(pk__in=wanted).values_list("pk", flat=True))


def _apply_bullet(bullet: ExperienceBullet, fields: BulletFields) -> None:
    track_ids = known_tracks(fields.track_ids)
    if len(track_ids) != len(set(fields.track_ids)):
        raise UnknownTrack("unknown track")
    bullet.text = fields.text
    bullet.evidence_level = fields.evidence_level
    bullet.metrics = distinct(fields.metrics)
    bullet.skills = distinct(fields.skills)
    bullet.track_ids = track_ids


def add_bullet(role: ExperienceRole, fields: BulletFields) -> ExperienceBullet:
    with transaction.atomic():
        last = role.bullets.aggregate(last=Max("position"))["last"]
        bullet = ExperienceBullet(role=role, position=0 if last is None else last + 1)
        _apply_bullet(bullet, fields)
        bullet.save()
    return bullet


def update_bullet(bullet: ExperienceBullet, fields: BulletFields) -> ExperienceBullet:
    _apply_bullet(bullet, fields)
    bullet.save()
    return bullet


def bullet_fields(bullet: ExperienceBullet) -> BulletFields:
    return BulletFields(
        text=bullet.text,
        evidence_level=EvidenceLevel(bullet.evidence_level),
        metrics=bullet.metrics,
        skills=bullet.skills,
        track_ids=known_tracks(bullet.track_ids),
    )


def move_bullet(bullet: ExperienceBullet, position: int) -> None:
    """Put the bullet at ``position`` within its role and renumber the role's bullets from 0."""
    with transaction.atomic():
        siblings = list(
            ExperienceBullet.objects.select_for_update()
            .filter(role_id=bullet.role_id)
            .order_by("position", "id")
        )
        ordered = [sibling for sibling in siblings if sibling.pk != bullet.pk]
        ordered.insert(max(0, min(position, len(ordered))), bullet)
        for index, sibling in enumerate(ordered):
            if sibling.position != index:
                sibling.position = index
                sibling.save(update_fields=["position", "updated_at"])
