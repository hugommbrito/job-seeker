"""A track's reviewed evidence: the bank's bullets that count toward it, as text.

Everything in the bank was reviewed by the person before it was saved, so this is a statement
they stand behind. It is what a posting is compared with, and later what it is judged against.
A bullet linked to no track counts toward every track.
"""

from __future__ import annotations

from dataclasses import dataclass

from apps.experience.models import ExperienceBullet, ExperienceRole
from apps.profiles.models import Track

# Enough for a long career's bullets, and bounded, because it is sent with every judging call.
MAX_CHARS = 12_000


@dataclass(frozen=True)
class EvidenceBullet:
    id: int
    text: str
    evidence_level: str
    skills: tuple[str, ...]


@dataclass(frozen=True)
class RoleEvidence:
    heading: str
    bullets: tuple[EvidenceBullet, ...]


def evidence_for(track: Track) -> list[RoleEvidence]:
    """In a tenant context: the roles and bullets that count toward a track, newest first."""
    bullets: dict[int, list[EvidenceBullet]] = {}
    for bullet in ExperienceBullet.objects.order_by("position", "id"):
        if bullet.track_ids and track.pk not in bullet.track_ids:
            continue
        bullets.setdefault(bullet.role_id, []).append(
            EvidenceBullet(bullet.pk, bullet.text, bullet.evidence_level, tuple(bullet.skills))
        )
    evidence = []
    for role in ExperienceRole.objects.order_by("-is_current", "-started", "-id"):
        period = " - ".join(
            part for part in (role.started, "now" if role.is_current else role.ended) if part
        )
        heading = f"{role.title}, {role.organisation}" + (f" ({period})" if period else "")
        # A role with no bullets still says what the person was: a degree, a title.
        evidence.append(RoleEvidence(heading, tuple(bullets.get(role.pk, ()))))
    return evidence


def as_text(evidence: list[RoleEvidence], *, with_ids: bool = False) -> str:
    """The evidence as plain text. With ids, each bullet is preceded by the id a verdict cites."""
    lines: list[str] = []
    for role in evidence:
        lines.append(role.heading)
        for bullet in role.bullets:
            prefix = f"[{bullet.id}] ({bullet.evidence_level}) " if with_ids else "- "
            lines.append(f"{prefix}{bullet.text}")
        lines.append("")
    return "\n".join(lines).strip()[:MAX_CHARS]


def track_text(track: Track, evidence: list[RoleEvidence]) -> str:
    """What a track is, for comparing postings with it: its titles, its summary, its evidence."""
    parts = [
        ", ".join(track.target_titles),
        track.summary,
        as_text(evidence),
    ]
    return "\n\n".join(part for part in parts if part)
