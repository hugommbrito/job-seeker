"""Background work on captured postings."""

from __future__ import annotations

from datetime import timedelta

from celery import shared_task
from django.utils import timezone

from apps.accounts.models import Role, User
from apps.llm.models import CallOutcome, Origin
from apps.llm.service import TaskResult, run_task
from apps.operations.runs import recorded
from apps.postings import url_capture
from apps.postings.extraction import (
    CAPTURE_EXTRACTION,
    MAX_POSTING_CHARS,
    CaptureExtraction,
    model_input,
    verify,
    with_structured,
)
from apps.postings.fetching import GuardedFetcher
from apps.postings.models import CaptureSource, ExtractionStatus, SalaryOrigin, UserPosting
from apps.postings.services import content_hash
from apps.sources.http import PoliteClient
from apps.tenancy.context import tenant_context

# A capture still being read after this long was never picked up (the broker or the worker was
# down). It is handed back to the user to fill in, instead of waiting forever.
STALLED_AFTER = timedelta(minutes=15)


@shared_task(name="postings.extract_capture")
def extract_capture(user_id: int, capture_id: int) -> None:
    with tenant_context(user_id):
        capture = UserPosting.objects.filter(
            pk=capture_id, extraction_status=ExtractionStatus.PENDING
        ).first()
        if capture is None:
            return
        text, url = capture.description_text, capture.url

    # The model call happens here, outside any tenant context: that is an open transaction.
    result: TaskResult[CaptureExtraction] = run_task(
        user_id=user_id,
        task=CAPTURE_EXTRACTION,
        entity=("user_posting", capture_id),
        origin=Origin.ASKED,
        content=model_input(text, url),
    )

    with tenant_context(user_id):
        capture = UserPosting.objects.filter(pk=capture_id).first()
        if capture is None:  # discarded while it was being read
            return
        from_source = capture.source == CaptureSource.URL
        if result.outcome == CallOutcome.OK and result.output is not None:
            proposal = verify(result.output, text)
            # What the source itself stated wins over what was read from the text.
            capture.extraction = with_structured(proposal, capture) if from_source else proposal
            capture.extraction_status = ExtractionStatus.EXTRACTED
            capture.extraction_error = ""
        else:
            # Without the model, what the source stated is still there to review.
            capture.extraction = with_structured(None, capture) if from_source else None
            capture.extraction_status = ExtractionStatus.NOT_EVALUATED
            capture.extraction_error = result.outcome
        capture.save(update_fields=["extraction", "extraction_status", "extraction_error"])


def _fetch_failed(user_id: int, capture_id: int, reason: str) -> None:
    with tenant_context(user_id):
        UserPosting.objects.filter(pk=capture_id).update(
            extraction_status=ExtractionStatus.NOT_EVALUATED,
            extraction_error=reason[:32],
            updated_at=timezone.now(),
        )


@shared_task(name="postings.fetch_capture")
def fetch_capture(user_id: int, capture_id: int) -> None:
    """Read the posting at a capture's address, then have its text read like a pasted one."""
    with tenant_context(user_id):
        capture = UserPosting.objects.filter(
            pk=capture_id, source=CaptureSource.URL, extraction_status=ExtractionStatus.PENDING
        ).first()
        if capture is None:
            return
        url = capture.url
        # The guest's data is synthetic, and nothing is fetched on its behalf: the route is
        # closed to it, and this is the second lock on the same door.
        is_guest = User.objects.filter(pk=user_id, role=Role.DEMO).exists()
    if is_guest:
        _fetch_failed(user_id, capture_id, "denied")
        return

    # Outside any tenant context: both of these make network calls.
    http, fetcher = PoliteClient(), GuardedFetcher()
    try:
        captured = url_capture.capture(url, http, fetcher)
    except url_capture.CaptureFailed as failed:
        _fetch_failed(user_id, capture_id, failed.reason)
        return
    finally:
        http.close()
        fetcher.close()
    if len(captured.description_text) > MAX_POSTING_CHARS:
        # A whole page, not a posting. Cutting it would hide what was cut.
        _fetch_failed(user_id, capture_id, "too_long")
        return

    with tenant_context(user_id):
        capture = UserPosting.objects.filter(pk=capture_id).first()
        if capture is None:  # discarded while it was being fetched
            return
        capture.title = captured.title
        capture.company_name = captured.company_name
        capture.location_text = captured.location_text
        capture.workplace_type = captured.workplace_type
        capture.employment_type = captured.employment_type
        capture.description_text = captured.description_text
        capture.content_hash = content_hash(captured.description_text)
        if captured.salary_min is not None or captured.salary_max is not None:
            capture.salary_min, capture.salary_max = captured.salary_min, captured.salary_max
            capture.salary_currency = captured.salary_currency
            capture.salary_period = captured.salary_period
            capture.salary_origin = SalaryOrigin.STRUCTURED
        capture.application_deadline = captured.application_deadline
        capture.ai_screening = captured.ai_screening
        capture.raw = captured.raw
        capture.save()
    extract_capture(user_id, capture_id)


@shared_task(name="postings.sweep_stalled_captures")
def sweep_stalled_captures() -> None:
    cutoff = timezone.now() - STALLED_AFTER
    with recorded("postings.sweep_stalled_captures") as counts:
        counts["stalled"] = 0
        for user_id in User.objects.values_list("pk", flat=True):
            with tenant_context(user_id):
                counts["stalled"] += UserPosting.objects.filter(
                    extraction_status=ExtractionStatus.PENDING, updated_at__lt=cutoff
                ).update(
                    extraction_status=ExtractionStatus.NOT_EVALUATED,
                    extraction_error="stalled",
                    updated_at=timezone.now(),
                )
