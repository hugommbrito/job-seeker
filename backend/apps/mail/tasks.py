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

from apps.mail import accounts, fetching, proposing, reading
from apps.mail.people import people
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
        for user_id in people():
            stored = 0
            for account_id in fetching.due(user_id, timezone.now()):
                counts["mailboxes"] += 1
                for name, value in fetching.poll(user_id, account_id).items():
                    counts[name] = counts.get(name, 0) + value
                    stored += value if name in {"stored", "too_large"} else 0
            if stored:
                # On the worker, which has the gateway's key: reading needs the model, and the
                # mail reader is kept to the one thing that needs the mailbox.
                read_messages.delay(user_id)


@shared_task(name="mail.read")
def read_messages(user_id: int) -> None:
    """Read one person's new messages with the model, as soon as they are fetched, and propose
    what each would change."""
    reading.read_waiting(user_id)
    proposing.propose_for(user_id)


@shared_task(name="mail.read_waiting")
def read_everyones_waiting() -> None:
    """Messages not read yet: no gateway, the day's allowance used, a failed call. Rule 8: they
    wait, and are tried again here, never dropped. A message whose reading is settled gets its
    proposal here too."""
    with recorded("mail.read_waiting") as counts:
        counts["proposed"] = 0
        for user_id in people():
            for name, value in reading.read_waiting(user_id).items():
                counts[name] = counts.get(name, 0) + value
            counts["proposed"] += proposing.propose_for(user_id)
