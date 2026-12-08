"""Background work on documents being read into the experience bank."""

from __future__ import annotations

from datetime import timedelta

from celery import shared_task
from django.utils import timezone

from apps.accounts.models import User
from apps.experience.importing import BANK_IMPORT, BankProposal, model_input, review
from apps.experience.models import ExperienceImport, ImportStatus
from apps.experience.reading import Unreadable, document_text
from apps.llm.models import CallOutcome, Origin
from apps.llm.service import TaskResult, run_task
from apps.operations.runs import recorded
from apps.tenancy.context import tenant_context

# An import still being read after this long was never picked up, or its worker was stopped.
# It is handed back to the person instead of waiting forever.
STALLED_AFTER = timedelta(minutes=15)


def _not_evaluated(user_id: int, import_id: int, reason: str, text: str = "") -> None:
    with tenant_context(user_id):
        ExperienceImport.objects.filter(pk=import_id).update(
            status=ImportStatus.NOT_EVALUATED,
            error=reason[:32],
            content=None,
            text=text,
            updated_at=timezone.now(),
        )


# The model call may take minutes (LLM_TASKS["bank-import"]), so this task alone runs under
# longer limits than the worker's defaults.
@shared_task(name="experience.read_import", soft_time_limit=6 * 60, time_limit=7 * 60)
def read_import(user_id: int, import_id: int) -> None:
    with tenant_context(user_id):
        record = ExperienceImport.objects.filter(pk=import_id, status=ImportStatus.PENDING).first()
        if record is None:
            return
        filename, kind, text = record.filename, record.kind, record.text
        content = bytes(record.content) if record.content is not None else None

    # Parsing an uploaded file and calling the model both happen outside any tenant context,
    # which is an open transaction.
    if content is not None:
        try:
            text = document_text(filename, content)
        except Unreadable as unreadable:
            _not_evaluated(user_id, import_id, unreadable.reason)
            return
        with tenant_context(user_id):
            # The text is kept before the model is asked, so a failed call still leaves the
            # person something to copy from; the upload has done its job and is dropped.
            ExperienceImport.objects.filter(pk=import_id).update(
                text=text, content=None, updated_at=timezone.now()
            )

    result: TaskResult[BankProposal] = run_task(
        user_id=user_id,
        task=BANK_IMPORT,
        entity=("experience_import", import_id),
        origin=Origin.ASKED,
        content=model_input(text, kind),
    )

    if result.outcome != CallOutcome.OK or result.output is None:
        _not_evaluated(user_id, import_id, result.outcome, text)
        return
    proposal = review(result.output, text)
    with tenant_context(user_id):
        # Only while it is still being read: one that was discarded or read again meanwhile is
        # left as it is.
        ExperienceImport.objects.filter(pk=import_id, status=ImportStatus.PENDING).update(
            proposal=proposal, status=ImportStatus.PROPOSED, error="", updated_at=timezone.now()
        )


@shared_task(name="experience.sweep_stalled_imports")
def sweep_stalled_imports() -> None:
    cutoff = timezone.now() - STALLED_AFTER
    with recorded("experience.sweep_stalled_imports") as counts:
        counts["stalled"] = 0
        for user_id in User.objects.values_list("pk", flat=True):
            with tenant_context(user_id):
                counts["stalled"] += ExperienceImport.objects.filter(
                    status=ImportStatus.PENDING, updated_at__lt=cutoff
                ).update(
                    status=ImportStatus.NOT_EVALUATED,
                    error="stalled",
                    content=None,
                    updated_at=timezone.now(),
                )
