"""Mail work.

A task that opens a mailbox is named ``mailbox.*``. settings.CELERY_TASK_ROUTES sends those to
the `mail` queue, which only the mail reader reads: it is the one service with the key that
opens a stored password (ADR 0038). Everything after the fetch (reading a message with the
model, linking it to an application) is ``mail.*`` and runs on the ordinary worker, which has
the gateway's key and not this one.
"""

from __future__ import annotations

from celery import shared_task
from django.utils import timezone

from apps.mail import accounts, fetching
from apps.operations.runs import recorded


@shared_task(name="mailbox.check")
def check_account(user_id: int, account_id: int) -> str:
    """The first look at a mailbox just connected, or given a new password."""
    return accounts.check(user_id, account_id)


@shared_task(name="mailbox.poll")
def poll_mailboxes() -> None:
    """Every mailbox that is due, one after the other: there are a handful, and one connection
    at a time is all a provider sees from this server."""
    with recorded("mailbox.poll") as counts:
        counts.update({"mailboxes": 0, "stored": 0, "too_large": 0, "failed": 0, "more": 0})
        for user_id in fetching.people():
            for account_id in fetching.due(user_id, timezone.now()):
                counts["mailboxes"] += 1
                for name, value in fetching.poll(user_id, account_id).items():
                    counts[name] = counts.get(name, 0) + value
