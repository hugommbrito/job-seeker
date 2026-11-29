"""Writing one complete reading of a board into the catalog.

Identity is the source and the source's own id, so reading a board twice changes nothing. A
posting the board no longer lists is not closed at once: one reading that misses it may be the
source's mistake, so it is closed only after consecutive readings without it. Only a reading
that succeeded counts as an absence; a failed one says nothing about any posting.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from django.db import transaction

from apps.companies.models import Company
from apps.postings.models import JobPosting, SalaryOrigin, SalaryPeriod
from apps.postings.services import content_hash
from apps.sources.connectors.base import BoardReading, NormalisedPosting

# Complete readings a posting must be missing from before it is closed.
CLOSE_AFTER_MISSED = 2


def _fields(posting: NormalisedPosting, company: Company) -> dict[str, Any]:
    return {
        "company": company,
        "company_name": company.name,
        "title": posting.title,
        "url": posting.url,
        "apply_url": posting.apply_url,
        "location_text": posting.location_text,
        "locations": posting.locations,
        "city": posting.city,
        "region": posting.region,
        "country": posting.country,
        "workplace_type": posting.workplace_type,
        "employment_type": posting.employment_type,
        "description_text": posting.description_text,
        "content_hash": content_hash(posting.description_text),
        "published_at": posting.published_at,
        "source_updated_at": posting.source_updated_at,
        "raw": posting.raw,
    }


def _apply_salary(row: JobPosting, posting: NormalisedPosting) -> None:
    """A structured salary wins. Without one, a range read from the text earlier is left alone."""
    if posting.has_salary:
        row.salary_min, row.salary_max = posting.salary_min, posting.salary_max
        row.salary_currency = posting.salary_currency
        row.salary_period = posting.salary_period
        row.salary_origin = SalaryOrigin.STRUCTURED
    elif row.salary_origin == SalaryOrigin.STRUCTURED:
        # The source stated a range before and no longer does.
        row.salary_min = row.salary_max = None
        row.salary_currency = ""
        row.salary_period = SalaryPeriod.UNKNOWN
        row.salary_origin = SalaryOrigin.NONE


def store_reading(
    company: Company, source: str, reading: BoardReading, now: datetime
) -> dict[str, int]:
    """Upsert every posting of the reading, and count an absence for each one it lacks."""
    counts = {"fetched": len(reading.postings), "new": 0, "changed": 0, "reopened": 0, "closed": 0}
    # A source should not list an id twice; if it does, the last one is the one kept.
    by_id = {posting.source_id: posting for posting in reading.postings}
    with transaction.atomic():
        existing = {
            row.source_id: row
            for row in JobPosting.objects.select_for_update().filter(
                source=source, source_id__in=by_id
            )
        }
        for source_id, posting in by_id.items():
            fields = _fields(posting, company)
            row = existing.get(source_id)
            if row is None:
                row = JobPosting(source=source, source_id=source_id, first_seen_at=now)
                counts["new"] += 1
            else:
                counts["changed"] += row.content_hash != fields["content_hash"]
                counts["reopened"] += row.closed_at is not None
            for name, value in fields.items():
                setattr(row, name, value)
            # A language the source states is kept; one it does not state is left as it was.
            row.language = posting.language or row.language
            _apply_salary(row, posting)
            row.last_seen_at = now
            row.missed_runs = 0
            row.closed_at = None
            row.save()

        absent = (
            JobPosting.objects.select_for_update()
            .filter(source=source, company=company, closed_at__isnull=True)
            .exclude(source_id__in=by_id)
        )
        for row in absent:
            row.missed_runs += 1
            if row.missed_runs >= CLOSE_AFTER_MISSED:
                row.closed_at = now
                counts["closed"] += 1
            row.save(update_fields=["missed_runs", "closed_at"])
    return counts
