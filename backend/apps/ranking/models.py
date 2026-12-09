"""What the ranking keeps: a posting's vector, shared; and each person's score for a posting.

A score row exists for every posting a person can see, whatever happened to it. One that was
ruled out says by which filter and on what fact; one that could not be judged says why. That
row is the record that nothing was dropped in silence (project rule 2), and it holds everything
needed to compute the score again without asking anyone anything.
"""

from __future__ import annotations

from typing import ClassVar

from django.db import models
from pgvector.django import VectorField

from apps.postings.models import JobPosting
from apps.profiles.models import Track
from apps.tenancy.models import CatalogModel, TenantModel


class PostingEmbedding(CatalogModel):
    """A posting's title and description as a vector. Shared: it is the same for everyone.

    The model and the size are on the row, so that changing either leaves the old vectors
    recognisable and replaceable instead of silently compared with new ones.
    """

    posting = models.ForeignKey(JobPosting, on_delete=models.CASCADE, related_name="embeddings")
    model = models.CharField(max_length=100)
    dimensions = models.PositiveIntegerField()
    # The posting's text when it was embedded: a rewritten posting is embedded again.
    content_hash = models.CharField(max_length=64)
    embedding = VectorField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints: ClassVar = [
            models.UniqueConstraint(
                fields=["posting", "dimensions"], name="posting_embedding_once_per_size"
            ),
        ]

    def __str__(self) -> str:
        return f"embedding of posting {self.posting_id}"


class ScoreStage(models.TextChoices):
    FILTERED = "filtered", "Filtered"
    EMBEDDED = "embedded", "Compared with the tracks"
    JUDGED = "judged", "Judged"


class DismissReason(models.TextChoices):
    """Why the person set a posting aside. Empty when they gave no reason.

    The ones about the posting's fit are what the next set of labels asks about first; "company"
    is about the employer, not the ranking (ADR 0066).
    """

    NONE = "", "No reason given"
    WRONG_ROLE = "wrong_role", "Not the kind of work I do"
    SENIORITY = "seniority", "Wrong level"
    PLACE = "place", "Location or workplace"
    PAY = "pay", "Pay"
    COMPANY = "company", "Not this company or team"
    OTHER = "other", "Something else"


class PostingScore(TenantModel):
    posting = models.ForeignKey(JobPosting, on_delete=models.CASCADE, related_name="scores")
    stage = models.CharField(max_length=12, choices=ScoreStage.choices, default=ScoreStage.FILTERED)
    # Ruled out by a hard filter. The reasons, each with the values that decided it.
    eliminated = models.BooleanField(default=False)
    eliminations = models.JSONField(default=list, blank=True)
    # Facts a filter needed and the posting did not state. They never rule anything out.
    reviews = models.JSONField(default=list, blank=True)
    # The track the posting is closest to, and how close, between -1 and 1.
    track = models.ForeignKey(
        Track, null=True, blank=True, on_delete=models.SET_NULL, related_name="scores"
    )
    similarity = models.FloatField(null=True, blank=True)
    # Why there is no verdict: an outcome of apps.llm, "snippet", "over_cap", "no_tracks"...
    # Empty when there is one, or when its turn has not come.
    not_evaluated = models.CharField(max_length=32, blank=True, default="")
    # The per-requirement verdicts after the checks in code, and the seniority verdict.
    verdicts = models.JSONField(null=True, blank=True)
    # Shown to the person, never scored.
    risks = models.JSONField(default=list, blank=True)
    # Each component's value between 0 and 1, or null when it had nothing to go on.
    components = models.JSONField(default=dict, blank=True)
    # The points each component gave the final score; they add up to it.
    breakdown = models.JSONField(default=dict, blank=True)
    score = models.FloatField(null=True, blank=True)
    prompt_version = models.CharField(max_length=32, blank=True, default="")
    judged_at = models.DateTimeField(null=True, blank=True)
    # The application the person made from this posting, once they saved it to their board. It
    # keeps its own frozen copy of the posting; this link only says "already on your board".
    application = models.ForeignKey(
        "applications.Application",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="posting_scores",
    )
    # Set aside by the person: "not for me", and why. Ruled out with the reason "dismissed" until
    # they put it back. It never changes the score; it chooses what the next labels ask about.
    dismissed_at = models.DateTimeField(null=True, blank=True)
    dismissed_reason = models.CharField(
        max_length=16, choices=DismissReason.choices, blank=True, default="", db_default=""
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints: ClassVar = [
            models.UniqueConstraint(fields=["user", "posting"], name="posting_score_once"),
            models.CheckConstraint(
                condition=models.Q(dismissed_reason__in=DismissReason.values),
                name="posting_score_dismissed_reason_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(stage__in=ScoreStage.values), name="posting_score_stage_valid"
            ),
        ]
        indexes: ClassVar = [models.Index(fields=["user", "eliminated", "-score"])]

    def __str__(self) -> str:
        return f"score {self.pk} for posting {self.posting_id}"


class PostingExtraction(CatalogModel):
    """What a posting states, read once by the model and checked in code. Shared by everyone.

    It holds only what the posting says, never anything about a person, which is why it can be
    shared: the second person to need it pays nothing. One row per posting and prompt version,
    with the hash of the text it was read from, so a rewritten posting is read again.
    """

    posting = models.ForeignKey(JobPosting, on_delete=models.CASCADE, related_name="extractions")
    prompt_version = models.CharField(max_length=32)
    content_hash = models.CharField(max_length=64)
    # apps.ranking.extraction.Extracted, after its quotes were checked against the posting.
    data = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints: ClassVar = [
            models.UniqueConstraint(
                fields=["posting", "prompt_version"], name="posting_extraction_once_per_version"
            ),
        ]

    def __str__(self) -> str:
        return f"extraction of posting {self.posting_id} ({self.prompt_version})"


class NeedsReview(TenantModel):
    """Something about a posting that only the person can settle, and that changes its score.

    The first kind is an office nobody could locate for a job that is not remote: the commute
    was given a neutral credit meanwhile, and adding the office gives it a real one.
    """

    posting = models.ForeignKey(JobPosting, on_delete=models.CASCADE, related_name="reviews")
    kind = models.CharField(max_length=32)
    # What is missing, in words: the place the posting names, or the address it quotes.
    detail = models.CharField(max_length=300, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints: ClassVar = [
            models.UniqueConstraint(
                fields=["user", "posting", "kind"], name="needs_review_once_per_kind"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.kind} review {self.pk}"


class HiddenCompany(TenantModel):
    """A company whose postings the person does not want to see. Theirs alone: the company
    stays in the shared catalog, and everyone else still sees it.

    Kept by name as well as by id, because an aggregator's posting often has no company in the
    catalog, only the name its employer goes by.
    """

    company = models.ForeignKey(
        "companies.Company", null=True, blank=True, on_delete=models.CASCADE, related_name="+"
    )
    name = models.CharField(max_length=200)
    # The name reduced to what makes two spellings the same company (apps.sources.linking).
    name_key = models.CharField(max_length=200)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints: ClassVar = [
            models.UniqueConstraint(fields=["user", "name_key"], name="hidden_company_once"),
        ]

    def __str__(self) -> str:
        return f"hidden company {self.pk}"


class Stratum(models.TextChoices):
    """Where a posting stood in the ranking when the person labelled it."""

    RULED_OUT = "ruled_out", "Ruled out by a filter"
    NOT_JUDGED = "not_judged", "Passed the filters, not judged"
    JUDGED = "judged", "Judged"


class GoldenLabel(TenantModel):
    """What the person themselves says of a posting: the answer the ranking is measured against.

    A fit from 1 to 5, and a verdict on each must-have requirement. Given without seeing what
    the ranking said, so that it measures the ranking instead of repeating it. Labels are frozen
    into a versioned set before an evaluation; setting a posting aside in the feed never changes
    one, it only puts the posting first in line to be labelled.
    """

    posting = models.ForeignKey(JobPosting, on_delete=models.CASCADE, related_name="+")
    fit = models.PositiveSmallIntegerField()
    # The person's verdict on each must-have: [{"requirement_id", "quote", "verdict"}]. The
    # quote is the posting's words, kept so that a later reading that numbers the requirements
    # differently can still be matched.
    requirements = models.JSONField(default=list, blank=True)
    stratum = models.CharField(max_length=12, choices=Stratum.choices)
    note = models.CharField(max_length=500, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints: ClassVar = [
            models.UniqueConstraint(fields=["user", "posting"], name="golden_label_once"),
            models.CheckConstraint(
                condition=models.Q(fit__gte=1, fit__lte=5), name="golden_label_fit_1_to_5"
            ),
            models.CheckConstraint(
                condition=models.Q(stratum__in=Stratum.values), name="golden_label_stratum_valid"
            ),
        ]

    def __str__(self) -> str:
        return f"label {self.pk} for posting {self.posting_id}"
