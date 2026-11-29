"""Postings: the ones a user captured by hand, and the shared catalog collected from sources.

Two tables on purpose (decision 27 in the planning log). A capture is per-user data under
row-level security and never enters the catalog: a flag on a shared table would be one missed
predicate away from showing one person's capture to another. The two have the same fields, so
that ranking can read either.
"""

from __future__ import annotations

from typing import ClassVar

from django.db import models

from apps.tenancy.models import CatalogModel, TenantModel


class CaptureSource(models.TextChoices):
    PASTE = "paste", "Pasted text"
    URL = "url", "From a URL"


class ExtractionStatus(models.TextChoices):
    PENDING = "pending", "Being read"
    EXTRACTED = "extracted", "Read by the model"
    # The model was not asked, failed or refused. The user fills the fields in by hand.
    NOT_EVALUATED = "not_evaluated", "Not evaluated"


class WorkplaceType(models.TextChoices):
    REMOTE = "remote", "Remote"
    HYBRID = "hybrid", "Hybrid"
    ONSITE = "onsite", "On site"
    UNKNOWN = "unknown", "Unknown"


class EmploymentType(models.TextChoices):
    FULL_TIME = "full_time", "Full time"
    PART_TIME = "part_time", "Part time"
    CONTRACT = "contract", "Contract"
    TEMPORARY = "temporary", "Temporary"
    INTERNSHIP = "internship", "Internship"
    UNKNOWN = "unknown", "Unknown"


class SalaryPeriod(models.TextChoices):
    YEAR = "year", "Year"
    MONTH = "month", "Month"
    WEEK = "week", "Week"
    DAY = "day", "Day"
    HOUR = "hour", "Hour"
    UNKNOWN = "unknown", "Unknown"


class SalaryOrigin(models.TextChoices):
    """Where the salary came from: a source's structured field beats the posting's text."""

    STRUCTURED = "structured", "Structured field"
    TEXT = "text", "Posting text"
    NONE = "none", "Not stated"


class TriState(models.TextChoices):
    """A fact that may be undeterminable. Unknown never counts against a posting (rule 2)."""

    YES = "yes", "Yes"
    NO = "no", "No"
    UNKNOWN = "unknown", "Unknown"


class UserPosting(TenantModel):
    source = models.CharField(max_length=8, choices=CaptureSource.choices)
    url = models.URLField(max_length=2000, blank=True, default="")
    title = models.CharField(max_length=300, blank=True, default="")
    company_name = models.CharField(max_length=200, blank=True, default="")
    location_text = models.CharField(max_length=200, blank=True, default="")
    workplace_type = models.CharField(
        max_length=8, choices=WorkplaceType.choices, default=WorkplaceType.UNKNOWN
    )
    employment_type = models.CharField(
        max_length=12, choices=EmploymentType.choices, default=EmploymentType.UNKNOWN
    )
    # Untrusted text, kept as given and only ever rendered as text.
    description_text = models.TextField(blank=True, default="")
    salary_min = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    salary_max = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    salary_currency = models.CharField(max_length=3, blank=True, default="")
    salary_period = models.CharField(
        max_length=8, choices=SalaryPeriod.choices, default=SalaryPeriod.UNKNOWN
    )
    salary_origin = models.CharField(
        max_length=12, choices=SalaryOrigin.choices, default=SalaryOrigin.NONE
    )
    application_deadline = models.DateField(null=True, blank=True)
    language = models.CharField(max_length=8, blank=True, default="")
    ai_screening = models.CharField(
        max_length=8, choices=TriState.choices, default=TriState.UNKNOWN
    )
    existing_vacancy = models.CharField(
        max_length=8, choices=TriState.choices, default=TriState.UNKNOWN
    )
    # What a source returned for a URL capture, as received.
    raw = models.JSONField(default=dict, blank=True)
    content_hash = models.CharField(max_length=64, blank=True, default="")

    extraction_status = models.CharField(
        max_length=16, choices=ExtractionStatus.choices, default=ExtractionStatus.PENDING
    )
    # The model's proposal after the checks in apps.postings.extraction, for the review screen.
    extraction = models.JSONField(null=True, blank=True)
    # Why there is no proposal: an outcome of apps.llm, or "stalled". Machine-readable.
    extraction_error = models.CharField(max_length=32, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=models.Q(source__in=CaptureSource.values),
                name="user_posting_source_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(extraction_status__in=ExtractionStatus.values),
                name="user_posting_extraction_status_valid",
            ),
        ]

    def __str__(self) -> str:
        return f"captured posting {self.pk}"


class JobPosting(CatalogModel):
    """A posting collected from a source's public API. Shared, with no user column.

    Its identity is the source and the source's own id, so a posting is one row however many
    times it is read. The same job seen through a second source is a second row that points at
    the first with ``canonical_posting``; rows are never merged, because merging would have to
    choose whose fields are right.

    A person never reads this table directly: they see a posting only through a company they
    follow or a search they saved.
    """

    source = models.CharField(max_length=16)
    source_id = models.CharField(max_length=200)
    company = models.ForeignKey(
        "companies.Company",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="postings",
    )
    # As the source names it. An aggregator's posting may have no company in the catalog.
    company_name = models.CharField(max_length=200, blank=True, default="")
    title = models.CharField(max_length=300)
    url = models.URLField(max_length=2000, blank=True, default="")
    apply_url = models.URLField(max_length=2000, blank=True, default="")
    # The source's own words for where the job is, and every place it lists.
    location_text = models.CharField(max_length=300, blank=True, default="")
    locations = models.JSONField(default=list, blank=True)
    # Only when the source gives them as separate fields; never parsed out of the text above.
    city = models.CharField(max_length=100, blank=True, default="")
    region = models.CharField(max_length=100, blank=True, default="")
    country = models.CharField(max_length=100, blank=True, default="")
    workplace_type = models.CharField(
        max_length=8, choices=WorkplaceType.choices, default=WorkplaceType.UNKNOWN
    )
    employment_type = models.CharField(
        max_length=12, choices=EmploymentType.choices, default=EmploymentType.UNKNOWN
    )
    # Untrusted text, kept as given and only ever rendered as text.
    description_text = models.TextField(blank=True, default="")
    # An aggregator sends the first lines only. Such a posting can be found and filtered, but
    # not judged: judging needs the whole text, from the employer's own board or pasted.
    description_is_snippet = models.BooleanField(default=False, db_default=False)
    content_hash = models.CharField(max_length=64, blank=True, default="")
    language = models.CharField(max_length=8, blank=True, default="")
    salary_min = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    salary_max = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    salary_currency = models.CharField(max_length=3, blank=True, default="")
    salary_period = models.CharField(
        max_length=8, choices=SalaryPeriod.choices, default=SalaryPeriod.UNKNOWN
    )
    salary_origin = models.CharField(
        max_length=12, choices=SalaryOrigin.choices, default=SalaryOrigin.NONE
    )
    application_deadline = models.DateField(null=True, blank=True)
    # Whether the source itself carries the employer's notice that AI is used in screening.
    # Only ever "yes" or "unknown" from a source: no notice there is not a statement of none.
    ai_screening = models.CharField(
        max_length=8, choices=TriState.choices, default=TriState.UNKNOWN, db_default="unknown"
    )
    # When the source was asked for this one posting by itself, which for some sources is the
    # only way to learn its pay range. Asked once, and only for a posting about to be judged.
    detail_fetched_at = models.DateTimeField(null=True, blank=True)
    published_at = models.DateTimeField(null=True, blank=True)
    source_updated_at = models.DateTimeField(null=True, blank=True)
    first_seen_at = models.DateTimeField()
    last_seen_at = models.DateTimeField()
    # Set only after the posting was absent from consecutive complete readings of its board:
    # one reading that misses it may be the source's mistake.
    closed_at = models.DateTimeField(null=True, blank=True)
    missed_runs = models.PositiveSmallIntegerField(default=0)
    canonical_posting = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.SET_NULL, related_name="duplicates"
    )
    # What the source returned, as received.
    raw = models.JSONField(default=dict, blank=True)

    class Meta:
        constraints: ClassVar = [
            models.UniqueConstraint(fields=["source", "source_id"], name="job_posting_identity"),
        ]
        indexes: ClassVar = [
            models.Index(fields=["company", "closed_at"]),
            models.Index(fields=["content_hash"]),
        ]

    def __str__(self) -> str:
        return f"{self.source} posting {self.source_id}"
