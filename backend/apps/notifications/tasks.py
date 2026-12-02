"""Scheduled notification work: reading the bot's messages and pushing what is waiting."""

from __future__ import annotations

import logging

from celery import shared_task
from django.conf import settings

from apps.notifications import digest, reminders, service
from apps.notifications.email import get_mailer
from apps.notifications.service import Senders
from apps.notifications.telegram import TelegramUnavailable, get_bot
from apps.notifications.webpush import Misconfigured, get_pusher
from apps.operations.runs import recorded
from apps.profiles.clock import user_today
from apps.profiles.models import Profile
from apps.profiles.settings import NotifySettings, read
from apps.tenancy.context import tenant_context

logger = logging.getLogger(__name__)


class TelegramHalfConfigured(Exception):
    """The bot's username is set and the worker has no token for it."""


@shared_task(name="notifications.poll_telegram")
def poll_telegram() -> None:
    with recorded("notifications.poll_telegram") as counts:
        bot = get_bot()
        if bot is None:
            if settings.TELEGRAM_BOT_USERNAME:
                # Settings offers a link (it needs only the username) that nobody will read. No
                # bot at all is a choice; half of one is a mistake, and every run says so.
                counts["token_missing"] = 1
                raise TelegramHalfConfigured(
                    "TELEGRAM_BOT_USERNAME is set and the worker has no TELEGRAM_BOT_TOKEN"
                )
            counts["not_configured"] = 1
            return
        try:
            counts.update(service.poll_telegram(bot))
        except TelegramUnavailable as error:
            counts[str(error)] = 1
            raise


def senders(counts: dict[str, int] | None = None) -> Senders:
    """Whatever this server can push with. A key pair set up wrongly is not "off": it is said,
    in the run's counts and in the log, and the other channels carry on."""
    try:
        pusher = get_pusher()
    except Misconfigured as error:
        pusher = None
        logger.error("web push is set up wrongly: %s", error)
        if counts is not None:
            counts["webpush_misconfigured"] = 1
    return Senders(bot=get_bot(), mailer=get_mailer(), pusher=pusher)


@shared_task(name="notifications.deliver")
def deliver() -> None:
    with recorded("notifications.deliver") as counts:
        available = senders(counts)
        for user_id in service.recipients():
            for name, value in service.deliver_pending(user_id, available).items():
                counts[name] = counts.get(name, 0) + value


@shared_task(name="notifications.deliver_user")
def deliver_user(user_id: int) -> None:
    """Push one user's waiting deliveries now, instead of at the next scheduled run."""
    service.deliver_pending(user_id, senders())


@shared_task(name="notifications.scan_reminders")
def scan_reminders() -> None:
    """Create every due reminder, then push them, one user at a time."""
    with recorded("notifications.scan_reminders") as counts:
        counts.update({"users": 0, "reminders": 0, "sent": 0})
        available = senders(counts)
        for user_id in service.recipients():
            with tenant_context(user_id):
                profile = Profile.objects.filter(user_id=user_id).first()
                preferences = read(
                    NotifySettings, profile.notify if profile else {}, f"profile of {user_id}"
                )
                counts["reminders"] += reminders.create_due(user_today(), preferences)
            # Outside the tenant context: delivery calls the bot.
            counts["sent"] += service.deliver_pending(user_id, available)["sent"]
            counts["users"] += 1


@shared_task(name="notifications.send_digests")
def send_digests() -> None:
    """Ask, for each person, whether their digest's hour has come and today's is still owed."""
    with recorded("notifications.send_digests") as counts:
        available = senders(counts)
        for user_id in service.recipients():
            outcome = digest.send_due(user_id, available)
            counts[outcome] = counts.get(outcome, 0) + 1
