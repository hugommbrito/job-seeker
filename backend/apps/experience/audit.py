"""The consistency audit: where a person's own sources disagree about their roles.

A recruiter who reads a CV and then the person's public profile notices when a start date or a
title differs between the two, and reads it as carelessness or worse. The sources compared are
the bank and every document the person had read into it (a CV, a profile export), as the reading
proposed them. Each role is matched across sources by its organisation and then by how alike the
titles and dates are; a matched role whose title, start or end differs between sources is a
difference, shown with each source's value.

Nothing here asks a model or changes a source. The differences are worked out each time from what
is stored, so one fixed at its source disappears on its own; the person can also tick one off as
seen (``AuditMark``), by a key that names the differing values, so a tick never hides a new
difference.

Only what is certainly a contradiction counts. A date given as "2021" in one source and "2021-03"
in another is the same date told less precisely; a source that does not state a date says
nothing either way.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any, Literal

from django.utils import timezone

from apps.cv.document import month_year
from apps.experience.models import (
    AuditMark,
    ExperienceImport,
    ExperienceRole,
    ImportKind,
    RoleKind,
)
from apps.sources.linking import name_key, title_key

Field = Literal["title", "started", "ended"]
# How alike two roles at one organisation must be to be taken for the same role.
SAME_ROLE = 0.5
CURRENT = "current"

_KIND_LABELS = {
    ImportKind.CV: "CV",
    ImportKind.PROFILE_EXPORT: "Profile export",
    ImportKind.OTHER: "Document",
}


@dataclass(frozen=True)
class Source:
    key: str
    label: str


@dataclass(frozen=True)
class RoleView:
    source: Source
    education: bool
    title: str
    organisation: str
    started: str
    ended: str
    is_current: bool


@dataclass
class Difference:
    key: str
    field: Field
    organisation: str
    title: str
    # (source label, the value in words), in source order.
    values: list[tuple[str, str]]


# --- The sources


def _import_label(record: ExperienceImport) -> str:
    when = timezone.localtime(record.created_at).date().isoformat()
    name = record.filename or "pasted text"
    return f"{_KIND_LABELS[ImportKind(record.kind)]} · {name} · {when}"


def sources() -> list[RoleView]:
    """In a tenant context: every role in every source, the bank first, then each document in
    the order it was read."""
    bank = Source("bank", "Your bank")
    roles = [
        RoleView(
            bank,
            role.kind == RoleKind.EDUCATION,
            role.title,
            role.organisation,
            role.started,
            role.ended,
            role.is_current,
        )
        for role in ExperienceRole.objects.order_by("-is_current", "-started", "id")
    ]
    documents = ExperienceImport.objects.filter(proposal__isnull=False).order_by("created_at", "id")
    for record in documents:
        source = Source(f"import:{record.pk}", _import_label(record))
        for proposed in (record.proposal or {}).get("roles", []):
            roles.append(
                RoleView(
                    source,
                    proposed.get("kind") == RoleKind.EDUCATION,
                    proposed.get("title", ""),
                    proposed.get("organisation", ""),
                    proposed.get("started", ""),
                    proposed.get("ended", ""),
                    bool(proposed.get("is_current")),
                )
            )
    return roles


# --- Matching a role across sources


def _months(value: str, *, missing_month: int) -> int | None:
    if not value:
        return None
    year, _, month = value.partition("-")
    return int(year) * 12 + (int(month) if month else missing_month)


def _span(role: RoleView) -> tuple[int | None, int | None]:
    start = _months(role.started, missing_month=1)
    end = 10**6 if role.is_current else _months(role.ended, missing_month=12)
    return start, end if end is not None else start


def _likeness(a: RoleView, b: RoleView) -> float:
    """Between 0 and 1: how alike the titles are, and whether the periods overlap."""
    words_a, words_b = set(title_key(a.title).split()), set(title_key(b.title).split())
    titles = len(words_a & words_b) / len(words_a | words_b) if words_a | words_b else 0.0
    (start_a, end_a), (start_b, end_b) = _span(a), _span(b)
    if None in (start_a, end_a, start_b, end_b):
        overlap = 0.5
    else:
        overlap = float(start_a <= end_b and start_b <= end_a)  # type: ignore[operator]
    return 0.6 * titles + 0.4 * overlap


def matched(roles: list[RoleView]) -> list[list[RoleView]]:
    """Roles grouped into "the same role as told by several sources", in source order.

    Within one organisation, each role joins the most alike group that has nothing yet from
    its own source, if it is alike enough; otherwise it starts a group. A role without an
    organisation is matched with nothing.
    """
    by_place: dict[tuple[str, bool], list[RoleView]] = {}
    for role in roles:
        key = name_key(role.organisation)
        if key:
            by_place.setdefault((key, role.education), []).append(role)
    groups: list[list[RoleView]] = []
    for members in by_place.values():
        local: list[list[RoleView]] = []
        for role in members:
            best: list[RoleView] | None = None
            best_score = 0.0
            for group in local:
                if any(other.source == role.source for other in group):
                    continue
                score = max(_likeness(role, other) for other in group)
                if score > best_score:
                    best, best_score = group, score
            if best is not None and best_score >= SAME_ROLE:
                best.append(role)
            else:
                local.append([role])
        groups.extend(local)
    return [group for group in groups if len({role.source for role in group}) > 1]


# --- What differs


def _dates_conflict(a: str, b: str) -> bool:
    """Whether two partial dates cannot both be right. Precision alone is not a conflict."""
    year_a, _, month_a = a.partition("-")
    year_b, _, month_b = b.partition("-")
    return year_a != year_b or bool(month_a and month_b and month_a != month_b)


def _end_value(role: RoleView) -> str:
    return CURRENT if role.is_current else role.ended


def _ends_conflict(a: str, b: str) -> bool:
    if CURRENT in (a, b):
        return a != b
    return _dates_conflict(a, b)


def _in_words(field_name: Field, value: str) -> str:
    if field_name == "title":
        return value
    if value == CURRENT:
        return "Present"
    return month_year(value, "en-CA")


def _key(field_name: Field, place: str, values: list[tuple[Source, str]]) -> str:
    canonical = json.dumps(
        [field_name, place, sorted((source.key, value) for source, value in values)],
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


def differences(roles: list[RoleView] | None = None) -> list[Difference]:
    """In a tenant context (unless ``roles`` is given): every difference, in source order."""
    found: list[Difference] = []
    for group in matched(sources() if roles is None else roles):
        anchor = group[0]
        place = name_key(anchor.organisation)
        checks: list[tuple[Field, list[tuple[Source, str]], Any]] = [
            (
                "title",
                [(role.source, role.title) for role in group if role.title],
                lambda a, b: title_key(a) != title_key(b),
            ),
            (
                "started",
                [(role.source, role.started) for role in group if role.started],
                _dates_conflict,
            ),
            (
                "ended",
                [(role.source, _end_value(role)) for role in group if _end_value(role)],
                _ends_conflict,
            ),
        ]
        for field_name, values, conflict in checks:
            if not any(
                conflict(first[1], second[1])
                for index, first in enumerate(values)
                for second in values[index + 1 :]
            ):
                continue
            found.append(
                Difference(
                    key=_key(field_name, place, values),
                    field=field_name,
                    organisation=anchor.organisation,
                    title=anchor.title,
                    values=[
                        (source.label, _in_words(field_name, value)) for source, value in values
                    ],
                )
            )
    return found


def checked_keys() -> set[str]:
    """In a tenant context: the differences the person ticked off."""
    return set(AuditMark.objects.values_list("key", flat=True))
