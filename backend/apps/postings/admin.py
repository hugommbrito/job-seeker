from __future__ import annotations

from django.contrib import admin

from apps.postings.models import JobPosting
from config.admin import ReadOnly, site


@admin.register(JobPosting, site=site)
class JobPostingAdmin(ReadOnly, admin.ModelAdmin):  # type: ignore[type-arg]
    """The collected postings, to look at. They are written by the sources, never by hand."""

    list_display = (
        "title",
        "company_name",
        "source",
        "location_text",
        "first_seen_at",
        "closed_at",
    )
    list_filter = ("source", "workplace_type", "description_is_snippet")
    search_fields = ("title", "company_name", "source_id")
    date_hierarchy = "first_seen_at"
    # The posting's text is untrusted; the admin's templates escape it like any other value.
    exclude = ("raw",)
