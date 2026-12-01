"""Mail work.

A task that opens a mailbox is named ``mailbox.*``. settings.CELERY_TASK_ROUTES sends those to
the `mail` queue, which only the mail reader reads: it is the one service with the key that
opens a stored password (ADR 0038). Everything after the fetch (reading a message with the
model, linking it to an application) is ``mail.*`` and runs on the ordinary worker, which has
the gateway's key and not this one.
"""

from __future__ import annotations

from celery import shared_task

from apps.mail import accounts


@shared_task(name="mailbox.check")
def check_account(user_id: int, account_id: int) -> str:
    """The first look at a mailbox just connected, or given a new password."""
    return accounts.check(user_id, account_id)
