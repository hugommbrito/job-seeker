"""Choosing the bank bullets a tailored CV starts from, and the order they go in when it is long.

Everything here is code over what is stored: the bullets that count toward the track, the
analysis's verdicts (which cite the bullets each requirement rests on) and the posting's tools.
A bullet earns its place by the requirements it supports (a must-have three times a nice-to-have,
half for a partial verdict), by the posting's tools it is tagged with, and a little by how
recent its role is. Each role keeps a few; the current or latest role keeps a few more.

The same numbers give each line its priority: the least relevant lines, and among equals the
older ones, are the first dropped when the CV runs past two pages.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from apps.experience.models import ExperienceBullet, ExperienceRole, RoleKind
from apps.profiles.models import Track

MAX_LINES = 18
FIRST_ROLE_LINES = 6
ROLE_LINES = 4
MUST, NICE = 3.0, 1.0
# Roles that are part of the record whether or not a bullet of theirs is chosen.
ALWAYS_SHOWN = (RoleKind.WORK, RoleKind.EDUCATION)


@dataclass
class Pick:
    bullet: ExperienceBullet
    role_index: int
    score: float
    requirement_ids: list[str] = field(default_factory=list)


def roles_in_order() -> list[ExperienceRole]:
    """In a tenant context: the roles as a CV lists them, current and latest first."""
    return list(ExperienceRole.objects.order_by("-is_current", "-started", "-ended", "id"))


def counts_toward(bullet: ExperienceBullet, track: Track | None) -> bool:
    return track is None or not bullet.track_ids or track.pk in bullet.track_ids


def pick(
    track: Track | None, extraction: dict[str, Any] | None, verdicts: dict[str, Any] | None
) -> tuple[list[ExperienceRole], list[Pick]]:
    """In a tenant context: the roles the CV shows, and the bullets chosen, most important
    first."""
    roles = roles_in_order()
    index_of = {role.pk: index for index, role in enumerate(roles)}
    importance = {
        requirement["id"]: requirement["importance"]
        for requirement in (extraction or {}).get("requirements", [])
    }
    stack = {term.casefold() for term in (extraction or {}).get("stack", [])}
    support: dict[int, tuple[float, list[str]]] = {}
    for verdict in (verdicts or {}).get("requirements", []):
        if verdict["verdict"] not in ("met", "partial"):
            continue
        weight = MUST if importance.get(verdict["requirement_id"]) == "must" else NICE
        weight *= 1.0 if verdict["verdict"] == "met" else 0.5
        for bullet_id in verdict["bullet_ids"]:
            points, cited = support.get(bullet_id, (0.0, []))
            support[bullet_id] = (points + weight, [*cited, verdict["requirement_id"]])

    candidates: list[Pick] = []
    for bullet in ExperienceBullet.objects.order_by("position", "id"):
        if bullet.role_id not in index_of or not counts_toward(bullet, track):
            continue
        role_index = index_of[bullet.role_id]
        points, cited = support.get(bullet.pk, (0.0, []))
        tools = sum(skill.casefold() in stack for skill in bullet.skills)
        recency = max(0.0, 1.0 - 0.2 * role_index)
        candidates.append(Pick(bullet, role_index, points + 0.5 * tools + recency, cited))

    ranked = sorted(
        candidates, key=lambda c: (-c.score, c.role_index, c.bullet.position, c.bullet.pk)
    )
    chosen: list[Pick] = []
    per_role: dict[int, int] = {}
    for candidate in ranked:
        room = FIRST_ROLE_LINES if candidate.role_index == 0 else ROLE_LINES
        if per_role.get(candidate.bullet.role_id, 0) >= room:
            continue
        chosen.append(candidate)
        per_role[candidate.bullet.role_id] = per_role.get(candidate.bullet.role_id, 0) + 1
        if len(chosen) >= MAX_LINES:
            break

    with_lines = {candidate.bullet.role_id for candidate in chosen}
    shown = [role for role in roles if role.kind in ALWAYS_SHOWN or role.pk in with_lines]
    return shown, chosen
