"""Application help's API: the analysis of an application's posting, and later its CV.

Mounted under ``/applications``: everything here belongs to one application, and another
person's application is simply not found (row-level security). Reads are open to the demo
account; anything that asks the model is denied to it.
"""

from __future__ import annotations

from datetime import datetime

from django.db import transaction
from django.http import HttpRequest
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja import Router, Schema, Status
from ninja.errors import HttpError

from apps.accounts.demo import demo_denied, demo_readable
from apps.applications.models import Application
from apps.cv import analysis as analysing
from apps.cv.models import AnalysisStatus, PostingAnalysis
from apps.cv.tasks import STALLED_AFTER, analyse_posting
from apps.experience.models import ExperienceBullet
from apps.tenancy.context import current_user_id

router = Router(tags=["application help"])


class EvidenceBulletOut(Schema):
    id: int
    text: str
    evidence_level: str


class AnalysedRequirementOut(Schema):
    id: str
    # The posting's own words, copied and checked. Untrusted: shown as text.
    quote: str
    importance: str
    category: str
    hands_on: bool
    verdict: str
    flags: list[str]
    bullets: list[EvidenceBulletOut]


class AnalysisOut(Schema):
    status: AnalysisStatus
    error: str
    track_id: int | None
    track_name: str
    language: str
    requirements_from: str
    requirements: list[AnalysedRequirementOut]
    # Between 0 and 1, or null when no requirement of that kind could be judged.
    coverage_must: float | None
    coverage_nice: float | None
    # Requirement ids: must-haves the bank shows nothing for, and anything left unknown.
    gaps: list[str]
    unclear: list[str]
    keywords_matched: list[str]
    keywords_missing: list[str]
    updated_at: datetime


class AnalysisIn(Schema):
    # The track to judge against; by default the one the feed matched, else the first active.
    track_id: int | None = None


def _application(application_id: int) -> Application:
    return get_object_or_404(Application, pk=application_id)


def _out(record: PostingAnalysis) -> AnalysisOut:
    seen = analysing.summary(record, analysing.bank_skills())
    cited = {bullet_id for view in seen.requirements for bullet_id in view.bullet_ids}
    bullets = {bullet.pk: bullet for bullet in ExperienceBullet.objects.filter(pk__in=cited)}
    return AnalysisOut(
        status=AnalysisStatus(record.status),
        error=record.error,
        track_id=record.track_id,
        track_name=record.track.name if record.track else "",
        language=record.language,
        requirements_from=record.requirements_from,
        requirements=[
            AnalysedRequirementOut(
                id=view.id,
                quote=view.quote,
                importance=view.importance,
                category=view.category,
                hands_on=view.hands_on,
                verdict=view.verdict,
                flags=list(view.flags),
                # A bullet removed from the bank since is no longer cited.
                bullets=[
                    EvidenceBulletOut(
                        id=bullets[bullet_id].pk,
                        text=bullets[bullet_id].text,
                        evidence_level=bullets[bullet_id].evidence_level,
                    )
                    for bullet_id in view.bullet_ids
                    if bullet_id in bullets
                ],
            )
            for view in seen.requirements
        ],
        coverage_must=seen.coverage_must,
        coverage_nice=seen.coverage_nice,
        gaps=seen.gaps,
        unclear=seen.unclear,
        keywords_matched=seen.keywords_matched,
        keywords_missing=seen.keywords_missing,
        updated_at=record.updated_at,
    )


@router.get("/{int:application_id}/analysis", response=AnalysisOut)
@demo_readable
def get_analysis(request: HttpRequest, application_id: int) -> AnalysisOut:
    record = get_object_or_404(
        PostingAnalysis.objects.select_related("track"), application=_application(application_id)
    )
    return _out(record)


@router.post("/{int:application_id}/analysis", response={202: AnalysisOut})
@demo_denied
def request_analysis(
    request: HttpRequest, application_id: int, payload: AnalysisIn
) -> Status[AnalysisOut]:
    """Read the application's posting against the bank, in the background."""
    application = _application(application_id)
    score = analysing.linked_score(application)
    track = analysing.choose_track(payload.track_id, score)
    if payload.track_id is not None and track is None:
        raise HttpError(404, "That track is not one of yours.")
    if track is None:
        raise HttpError(409, "Add a track first: requirements are judged against its evidence.")
    record = PostingAnalysis.objects.filter(application=application).first()
    if (
        record is not None
        and record.status == AnalysisStatus.PENDING
        and timezone.now() - record.updated_at < STALLED_AFTER
    ):
        raise HttpError(409, "This posting is already being read.")
    record = record or PostingAnalysis(application=application)
    record.track = track
    record.status = AnalysisStatus.PENDING
    record.error = ""
    record.save()
    user_id, analysis_id = current_user_id(), record.pk
    # After commit, so the worker sees the row; robust, so a broker that is down costs this
    # analysis (it can be asked for again), not the request.
    transaction.on_commit(lambda: analyse_posting.delay(user_id, analysis_id), robust=True)
    record.refresh_from_db()
    return Status(202, _out(record))
