"""Background work for application help: reading a posting against the bank."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from celery import shared_task
from django.utils import timezone

from apps.cv import analysis as analysing
from apps.cv.models import AnalysisStatus, PostingAnalysis
from apps.ranking.evidence import evidence_for
from apps.tenancy.context import tenant_context

# An analysis still being read after this long was never picked up, or its worker was stopped.
# It can then be asked for again.
STALLED_AFTER = timedelta(minutes=15)


def _finish(user_id: int, analysis_id: int, **fields: Any) -> None:
    with tenant_context(user_id):
        # Only while it is still being read: one asked for again meanwhile is left alone.
        PostingAnalysis.objects.filter(pk=analysis_id, status=AnalysisStatus.PENDING).update(
            updated_at=timezone.now(), **fields
        )


# Two model calls of up to two minutes each, so longer limits than the worker's defaults.
@shared_task(name="cv.analyse_posting", soft_time_limit=6 * 60, time_limit=7 * 60)
def analyse_posting(user_id: int, analysis_id: int) -> None:
    with tenant_context(user_id):
        record = (
            PostingAnalysis.objects.filter(pk=analysis_id, status=AnalysisStatus.PENDING)
            .select_related("application", "track")
            .first()
        )
        if record is None:
            return
        application = record.application
        posting = analysing.posting_of(application)
        facts = {
            "content_hash": analysing.content_hash(posting),
            "language": analysing.language_of(application, posting),
        }
        if not posting.description_text.strip():
            _finish(
                user_id, analysis_id, status=AnalysisStatus.NOT_EVALUATED, error="no_text", **facts
            )
            return
        track = record.track
        if track is None:
            _finish(
                user_id,
                analysis_id,
                status=AnalysisStatus.NOT_EVALUATED,
                error="no_tracks",
                **facts,
            )
            return
        score = analysing.linked_score(application)
        track_id, track_name, evidence = track.pk, track.name, evidence_for(track)

    # The model calls happen outside any tenant context, which is an open transaction.
    requirements = analysing.read_requirements(user_id, application.pk, posting, score)
    if requirements.data is None:
        _finish(
            user_id,
            analysis_id,
            status=AnalysisStatus.NOT_EVALUATED,
            error=requirements.outcome[:32],
            **facts,
        )
        return
    verdicts = analysing.reusable_verdicts(score, requirements, track_id)
    error = ""
    if verdicts is None:
        judged = analysing.judge(
            user_id, analysis_id, posting, requirements.data, track_name, evidence
        )
        verdicts, error = judged.data, ("" if judged.data is not None else judged.outcome)
    # The requirements are kept even when judging them failed: they are worth reading alone.
    _finish(
        user_id,
        analysis_id,
        status=AnalysisStatus.READY if verdicts is not None else AnalysisStatus.NOT_EVALUATED,
        error=error[:32],
        extraction=requirements.data,
        verdicts=verdicts,
        requirements_from=requirements.source,
        **facts,
    )
