"""What application help keeps per person: the analysis of a posting they are applying to.

An analysis belongs to an application and reads the application's own frozen copy of the
posting, so it works the same for a posting saved from the feed, one captured by hand and one
typed in. It stores what the model proposed after code checked it: the posting's requirements
with their quotes, and a verdict on each against the person's bank. Coverage, gaps and keywords
are worked out from those when they are read, never stored, so a change to the bank shows at
once.
"""

from __future__ import annotations

from typing import ClassVar

from django.db import models

from apps.applications.models import Application
from apps.profiles.models import Track
from apps.tenancy.models import TenantModel


class AnalysisStatus(models.TextChoices):
    PENDING = "pending", "Being read"
    READY = "ready", "Ready"
    # The model was not asked, failed or refused, or the posting has no text. Nothing is lost:
    # the application is as it was, and the analysis can be asked for again.
    NOT_EVALUATED = "not_evaluated", "Not evaluated"


class RequirementsFrom(models.TextChoices):
    # The shared reading the ranking made of the same text: no call was needed.
    CATALOG = "catalog", "The feed's reading"
    APPLICATION = "application", "Read for this application"


class PostingAnalysis(TenantModel):
    application = models.OneToOneField(
        Application, on_delete=models.CASCADE, related_name="analysis"
    )
    # The track whose evidence the requirements were judged against.
    track = models.ForeignKey(
        Track, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    status = models.CharField(
        max_length=16, choices=AnalysisStatus.choices, default=AnalysisStatus.PENDING
    )
    # Machine-readable: an outcome of apps.llm, "no_text", "no_tracks" or "stalled".
    error = models.CharField(max_length=32, blank=True, default="")
    # The title and text that were read, so a changed copy is read again.
    content_hash = models.CharField(max_length=64, blank=True, default="")
    # "en" or "fr": the language the posting is written in, which a tailored CV follows.
    language = models.CharField(max_length=8, blank=True, default="")
    requirements_from = models.CharField(
        max_length=12, choices=RequirementsFrom.choices, blank=True, default=""
    )
    # apps.ranking.extraction.Extracted after its checks, and apps.ranking.judging.check's
    # verdicts. Both say only what code let stand.
    extraction = models.JSONField(null=True, blank=True)
    verdicts = models.JSONField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=models.Q(status__in=AnalysisStatus.values),
                name="posting_analysis_status_valid",
            ),
        ]

    def __str__(self) -> str:
        return f"posting analysis {self.pk}"
