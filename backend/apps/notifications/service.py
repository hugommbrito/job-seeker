"""Creating notifications, linking a Telegram chat, and pushing pending deliveries.

Every function documents whether it runs inside the user's tenant context. Network calls (the
bot) always happen outside one, because a tenant context is an open transaction.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.accounts.models import Role, User
from apps.applications.models import Application
from apps.notifications.email import Mailer
from apps.notifications.models import (
    ChannelKind,
    Delivery,
    DeliveryStatus,
    Notification,
    NotificationChannel,
    TelegramPollState,
)
from apps.notifications.quiet import in_quiet_hours
from apps.notifications.telegram import Bot, SendResult, Update
from apps.notifications.webpush import Pusher
from apps.profiles.clock import user_zone
from apps.profiles.models import Profile
from apps.profiles.settings import NotifySettings, read
from apps.tenancy.context import current_user_id, tenant_context

logger = logging.getLogger(__name__)

LINK_TTL = timedelta(minutes=15)
# A delivery that failed this many times stops being retried; the notification stays in the app.
MAX_ATTEMPTS = 3
# Per user and run, so one user's backlog cannot hold up everyone else's.
DELIVERIES_PER_RUN = 20

# The only message the bot acts on: "/start <user id>_<one-time code>". Anything else sent to it
# is ignored; its text is never stored or logged.
_START = re.compile(r"^/start (\d{1,18})_([A-Za-z0-9_-]{16,43})$")


def _hash(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()


def notify(
    *,
    kind: str,
    dedupe_key: str,
    title: str,
    body: str = "",
    link: str = "",
    application: Application | None = None,
) -> Notification | None:
    """In a tenant context. Create the notification once per key; None if it already exists.

    The unique constraint on (user, dedupe_key) is what guarantees "exactly once", including
    when two runs of a task race.
    """
    try:
        with transaction.atomic():
            notification = Notification.objects.create(
                kind=kind,
                dedupe_key=dedupe_key,
                title=title[:200],
                body=body,
                link=link,
                application=application,
            )
    except IntegrityError:
        return None
    for channel in NotificationChannel.objects.filter(enabled=True, linked_at__isnull=False):
        Delivery.objects.create(notification=notification, channel=channel)
    return notification


@dataclass(frozen=True)
class LinkStart:
    url: str
    expires_at: datetime


def start_telegram_link(bot_username: str) -> LinkStart:
    """In a tenant context. A one-time deep link that ties the chat that opens it to this user."""
    code = secrets.token_urlsafe(16)
    expires_at = timezone.now() + LINK_TTL
    channel, _ = NotificationChannel.objects.get_or_create(kind=ChannelKind.TELEGRAM)
    channel.link_code_hash = _hash(code)
    channel.link_expires_at = expires_at
    channel.save(update_fields=["link_code_hash", "link_expires_at"])
    payload = f"{current_user_id()}_{code}"
    return LinkStart(url=f"https://t.me/{bot_username}?start={payload}", expires_at=expires_at)


def accept_link(update: Update) -> int | None:
    """Outside any tenant context. Link the chat if the update carries a valid code.

    Returns the chat id when a link was made. The user id in the payload only says where to
    look; the one-time code, stored as a hash in that user's own row, is what proves it.
    """
    match = _START.match(update.text.strip())
    if match is None or update.chat_id is None:
        return None
    user_id, code = int(match[1]), match[2]
    if not User.objects.filter(pk=user_id).exclude(role=Role.DEMO).exists():
        return None
    with tenant_context(user_id):
        channel = NotificationChannel.objects.filter(
            kind=ChannelKind.TELEGRAM,
            link_code_hash=_hash(code),
            link_expires_at__gt=timezone.now(),
        ).first()
        if channel is None:
            return None
        channel.config = {"chat_id": update.chat_id}
        channel.linked_at = timezone.now()
        channel.enabled = True
        channel.link_code_hash = ""
        channel.link_expires_at = None
        channel.save()
    return update.chat_id


LINKED = "Linked. Reminders from job-seeker will arrive in this chat."
NOT_LINKED = "That link has expired or is not valid. Open job-seeker's settings for a new one."


def poll_telegram(bot: Bot) -> dict[str, int]:
    """Outside any tenant context. Read what was sent to the bot and act on link requests."""
    state, _ = TelegramPollState.objects.get_or_create(pk=1)
    updates = bot.updates(state.next_offset)
    linked = 0
    for update in updates:
        chat_id = accept_link(update)
        if chat_id is not None:
            bot.send(chat_id, LINKED)
            linked += 1
        elif update.chat_id is not None and update.text.startswith("/start"):
            bot.send(update.chat_id, NOT_LINKED)
    if updates:
        state.next_offset = max(update.update_id for update in updates) + 1
        state.save(update_fields=["next_offset", "updated_at"])
    return {"updates": len(updates), "linked": linked}


def _absolute(link: str) -> str:
    return settings.APP_BASE_URL.rstrip("/") + link if link and settings.APP_BASE_URL else ""


def message_text(notification: Notification) -> str:
    parts = [notification.title, notification.body, _absolute(notification.link)]
    return "\n\n".join(part for part in parts if part)


def _chat_id(channel: NotificationChannel) -> int | None:
    value = channel.config.get("chat_id") if isinstance(channel.config, dict) else None
    return value if isinstance(value, int) else None


@dataclass(frozen=True)
class Senders:
    """What can push a message out, one per kind of channel. None where the server has none."""

    bot: Bot | None = None
    mailer: Mailer | None = None
    pusher: Pusher | None = None

    def kinds(self) -> list[str]:
        available = {
            ChannelKind.TELEGRAM: self.bot,
            ChannelKind.EMAIL: self.mailer,
            ChannelKind.WEBPUSH: self.pusher,
        }
        return [kind for kind, sender in available.items() if sender is not None]


@dataclass(frozen=True)
class _Job:
    delivery_id: int
    channel_id: int
    kind: str
    config: dict[str, Any]
    title: str
    body: str
    link: str
    text: str


def subscriptions(channel: NotificationChannel) -> list[dict[str, Any]]:
    """The browsers a web-push channel reaches. Validated where it is used, not here."""
    stored = channel.config.get("subscriptions") if isinstance(channel.config, dict) else None
    return [entry for entry in stored or [] if isinstance(entry, dict)]


def _push(job: _Job, pusher: Pusher) -> tuple[SendResult, list[str]]:
    """One message to every browser of the channel. Also returns the browsers that are gone."""
    targets = [entry for entry in job.config.get("subscriptions", []) if isinstance(entry, dict)]
    if not targets:
        return SendResult(False, "not_linked"), []
    # The app's own path, which the service worker opens on its own origin. Kept well inside
    # what one push message may carry.
    payload = json.dumps(
        {"title": job.title[:200], "body": job.body[:1000], "link": job.link},
        ensure_ascii=False,
    ).encode()
    results = [(entry.get("endpoint", ""), pusher.send(entry, payload)) for entry in targets]
    gone = [endpoint for endpoint, result in results if result.error == "gone"]
    if any(result.ok for _endpoint, result in results):
        return SendResult(True), gone
    if len(gone) == len(results):
        # Every browser unsubscribed. Like a blocked bot: stop until one subscribes again.
        return SendResult(False, "blocked"), gone
    failed = next(result for _endpoint, result in results if result.error != "gone")
    return failed, gone


def _send(job: _Job, senders: Senders, address: str) -> tuple[SendResult, list[str]]:
    if job.kind == ChannelKind.TELEGRAM and senders.bot is not None:
        chat_id = job.config.get("chat_id")
        if not isinstance(chat_id, int):
            return SendResult(False, "not_linked"), []
        return senders.bot.send(chat_id, job.text), []
    if job.kind == ChannelKind.EMAIL and senders.mailer is not None:
        if not address:
            return SendResult(False, "not_linked"), []
        # The title is the subject, so the body does not repeat it.
        body = "\n\n".join(part for part in (job.body, _absolute(job.link)) if part)
        return senders.mailer.send(address, job.title, body or job.title), []
    if job.kind == ChannelKind.WEBPUSH and senders.pusher is not None:
        return _push(job, senders.pusher)
    return SendResult(False, "no_sender"), []


def deliver_pending(
    user_id: int, senders: Senders | Bot | None, now: datetime | None = None
) -> dict[str, int]:
    """Outside any tenant context. Push this user's waiting deliveries, unless it is quiet time.

    A delivery on a channel this server cannot send to yet stays waiting, and is sent once it
    can. ``senders`` may be a bot alone, which is what there was before there were others.
    """
    if not isinstance(senders, Senders):
        senders = Senders(bot=senders)
    kinds = senders.kinds()
    now = now or timezone.now()
    counts = {"sent": 0, "failed": 0, "waiting": 0}
    with tenant_context(user_id):
        profile = Profile.objects.filter(user_id=user_id).first()
        preferences = read(
            NotifySettings, profile.notify if profile else {}, f"profile of {user_id}"
        )
        waiting = Delivery.objects.filter(status=DeliveryStatus.PENDING, channel__enabled=True)
        if not kinds or in_quiet_hours(preferences.quiet_hours, user_zone(), now):
            counts["waiting"] = waiting.count()
            return counts
        counts["waiting"] = waiting.exclude(channel__kind__in=kinds).count()
        # Claimed before sending: a crash after this point loses a push instead of repeating it.
        claimed = list(
            waiting.filter(channel__kind__in=kinds)
            .select_for_update(skip_locked=True, of=("self",))
            .select_related("notification", "channel")
            .order_by("created_at")[:DELIVERIES_PER_RUN]
        )
        # The address the person signs in with: where their email goes. Never logged.
        address = User.objects.filter(pk=user_id).values_list("email", flat=True).first() or ""
        jobs = []
        for delivery in claimed:
            delivery.status = DeliveryStatus.SENDING
            delivery.attempts += 1
            delivery.save(update_fields=["status", "attempts"])
            notification, channel = delivery.notification, delivery.channel
            jobs.append(
                _Job(
                    delivery_id=delivery.pk,
                    channel_id=channel.pk,
                    kind=channel.kind,
                    config=dict(channel.config) if isinstance(channel.config, dict) else {},
                    title=notification.title,
                    body=notification.body,
                    link=notification.link,
                    text=message_text(notification),
                )
            )

    results = [(job, *_send(job, senders, address)) for job in jobs]

    with tenant_context(user_id):
        for job, result, gone in results:
            if gone:
                _forget(job.channel_id, gone)
            delivery = Delivery.objects.get(pk=job.delivery_id)
            delivery.last_error = result.error[:100]
            if result.ok:
                delivery.status = DeliveryStatus.SENT
                delivery.sent_at = now
                counts["sent"] += 1
            elif result.error == "blocked":
                # The user left the chat, blocked the bot, or unsubscribed every browser: stop
                # trying until they link again.
                delivery.status = DeliveryStatus.FAILED
                NotificationChannel.objects.filter(pk=job.channel_id).update(enabled=False)
                counts["failed"] += 1
            elif delivery.attempts >= MAX_ATTEMPTS:
                delivery.status = DeliveryStatus.FAILED
                counts["failed"] += 1
            else:
                delivery.status = DeliveryStatus.PENDING
                counts["waiting"] += 1
            delivery.save(update_fields=["status", "last_error", "sent_at"])
    if counts["failed"]:
        logger.warning("user %s: %s delivery(ies) failed", user_id, counts["failed"])
    return counts


def _forget(channel_id: int, endpoints: list[str]) -> None:
    """In a tenant context: drop the browsers a push service said are gone."""
    channel = NotificationChannel.objects.select_for_update().filter(pk=channel_id).first()
    if channel is None:
        return
    kept = [entry for entry in subscriptions(channel) if entry.get("endpoint") not in endpoints]
    channel.config = {**channel.config, "subscriptions": kept}
    channel.save(update_fields=["config"])


def recipients() -> list[int]:
    """Users who get notifications: everyone but the guest, whose data is synthetic."""
    return list(User.objects.exclude(role=Role.DEMO).values_list("pk", flat=True))
