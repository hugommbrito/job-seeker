"""The in-app notification centre, and the channels that push notifications to a phone."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from django.conf import settings
from django.db import transaction
from django.http import HttpRequest
from django.utils import timezone
from ninja import Field, Router, Schema, Status
from ninja.errors import HttpError
from pydantic import StringConstraints

from apps.accounts.demo import demo_denied, demo_readable
from apps.notifications import service, webpush
from apps.notifications.models import ChannelKind, Notification, NotificationChannel
from apps.notifications.tasks import deliver_user
from apps.tenancy.context import current_user_id

router = Router(tags=["notifications"])
channels_router = Router(tags=["notifications"])


class NotificationOut(Schema):
    id: int
    kind: str
    title: str
    body: str
    link: str
    created_at: datetime
    read: bool

    @staticmethod
    def resolve_read(obj: Notification) -> bool:
        return obj.read_at is not None


class NotificationsOut(Schema):
    unread: int
    items: list[NotificationOut]


class ReadIn(Schema):
    # None marks every notification as read.
    ids: list[int] | None = Field(default=None, max_length=500)


@router.get("", response=NotificationsOut)
@demo_readable
def list_notifications(request: HttpRequest) -> dict[str, object]:
    rows = Notification.objects.order_by("-created_at", "-id")
    return {"unread": rows.filter(read_at__isnull=True).count(), "items": list(rows[:50])}


@router.post("/read", response={204: None})
@demo_denied
def mark_read(request: HttpRequest, payload: ReadIn) -> Status[None]:
    rows = Notification.objects.filter(read_at__isnull=True)
    if payload.ids is not None:
        rows = rows.filter(pk__in=payload.ids)
    rows.update(read_at=timezone.now())
    return Status(204, None)


class TelegramOut(Schema):
    # Whether this server has a bot at all.
    available: bool
    linked: bool
    enabled: bool
    # A link was started and has not expired.
    linking: bool


class EmailOut(Schema):
    # Whether this server has a mail server to send through.
    available: bool
    enabled: bool


class WebPushOut(Schema):
    available: bool
    # What a browser subscribes with. Empty when web push is not set up.
    public_key: str
    enabled: bool
    # How many browsers are subscribed.
    devices: int


class ChannelsOut(Schema):
    telegram: TelegramOut
    email: EmailOut
    webpush: WebPushOut


class LinkOut(Schema):
    url: str
    expires_at: datetime


def _channel(kind: ChannelKind) -> NotificationChannel | None:
    return NotificationChannel.objects.filter(kind=kind).first()


def _telegram() -> NotificationChannel | None:
    return _channel(ChannelKind.TELEGRAM)


@channels_router.get("", response=ChannelsOut)
@demo_readable
def list_channels(request: HttpRequest) -> ChannelsOut:
    channel = _telegram()
    linking = bool(
        channel and channel.link_expires_at is not None and channel.link_expires_at > timezone.now()
    )
    email, push = _channel(ChannelKind.EMAIL), _channel(ChannelKind.WEBPUSH)
    return ChannelsOut(
        telegram=TelegramOut(
            available=bool(settings.TELEGRAM_BOT_USERNAME),
            linked=bool(channel and channel.linked_at),
            enabled=bool(channel and channel.enabled),
            linking=linking,
        ),
        email=EmailOut(available=bool(settings.SMTP_HOST), enabled=bool(email and email.ready)),
        webpush=WebPushOut(
            available=bool(settings.VAPID_PUBLIC_KEY),
            public_key=settings.VAPID_PUBLIC_KEY,
            enabled=bool(push and push.ready),
            devices=len(service.subscriptions(push)) if push else 0,
        ),
    )


@channels_router.post("/telegram/link", response=LinkOut)
@demo_denied
def link_telegram(request: HttpRequest) -> LinkOut:
    if not settings.TELEGRAM_BOT_USERNAME:
        raise HttpError(409, "Telegram is not set up on this server.")
    start = service.start_telegram_link(settings.TELEGRAM_BOT_USERNAME)
    return LinkOut(url=start.url, expires_at=start.expires_at)


@channels_router.delete("/telegram", response={204: None})
@demo_denied
def unlink_telegram(request: HttpRequest) -> Status[None]:
    NotificationChannel.objects.filter(kind=ChannelKind.TELEGRAM).delete()
    return Status(204, None)


@channels_router.post("/telegram/test", response={201: NotificationOut})
@demo_denied
def test_telegram(request: HttpRequest) -> Status[Notification]:
    channel = _telegram()
    if channel is None or not channel.ready:
        raise HttpError(409, "Link Telegram first.")
    notification = service.notify(
        kind="test",
        dedupe_key=f"test:{timezone.now().isoformat()}",
        title="A test from job-seeker",
        body="If this arrived, reminders will too (outside your quiet hours).",
        link="/settings",
    )
    if notification is None:
        raise HttpError(409, "Try again in a moment.")
    user_id = current_user_id()
    transaction.on_commit(lambda: deliver_user.delay(user_id), robust=True)
    return Status(201, notification)


# --- Email: on or off, to the address the person signs in with


class SwitchIn(Schema):
    enabled: bool


@channels_router.put("/email", response={204: None})
@demo_denied
def switch_email(request: HttpRequest, payload: SwitchIn) -> Status[None]:
    if payload.enabled and not settings.SMTP_HOST:
        raise HttpError(409, "Email is not set up on this server.")
    NotificationChannel.objects.update_or_create(
        kind=ChannelKind.EMAIL,
        defaults={"enabled": payload.enabled},
        create_defaults={"enabled": payload.enabled, "linked_at": timezone.now()},
    )
    return Status(204, None)


# --- Browser notifications: one subscription per browser


# A person has a phone, a laptop, perhaps a work machine. Past this it is not a person's list.
MAX_BROWSERS = 5


class SubscriptionKeys(Schema):
    p256dh: Annotated[str, StringConstraints(min_length=1, max_length=200)]
    auth: Annotated[str, StringConstraints(min_length=1, max_length=100)]


class SubscriptionIn(Schema):
    """What a browser's `PushSubscription.toJSON()` gives."""

    endpoint: Annotated[str, StringConstraints(min_length=1, max_length=2000)]
    keys: SubscriptionKeys


class EndpointIn(Schema):
    endpoint: Annotated[str, StringConstraints(min_length=1, max_length=2000)]


@channels_router.post("/webpush/subscriptions", response={204: None})
@demo_denied
def subscribe_browser(request: HttpRequest, payload: SubscriptionIn) -> Status[None]:
    if not settings.VAPID_PUBLIC_KEY:
        raise HttpError(409, "Browser notifications are not set up on this server.")
    try:
        subscription = webpush.checked(payload.endpoint, payload.keys.p256dh, payload.keys.auth)
    except webpush.BadSubscription as error:
        # The address a push is sent to comes from the browser. Only a known push service is
        # accepted, so that this server cannot be pointed at anything else.
        raise HttpError(
            422, "This browser's push service is not one this server sends to."
        ) from error
    with transaction.atomic():
        channel, _created = NotificationChannel.objects.select_for_update().get_or_create(
            kind=ChannelKind.WEBPUSH, defaults={"linked_at": timezone.now()}
        )
        others = [
            entry
            for entry in service.subscriptions(channel)
            if entry.get("endpoint") != subscription["endpoint"]
        ]
        if len(others) >= MAX_BROWSERS:
            raise HttpError(409, f"At most {MAX_BROWSERS} browsers. Turn one off first.")
        channel.config = {"subscriptions": [*others, subscription]}
        channel.enabled = True
        channel.linked_at = channel.linked_at or timezone.now()
        channel.save(update_fields=["config", "enabled", "linked_at"])
    return Status(204, None)


@channels_router.post("/webpush/unsubscribe", response={204: None})
@demo_denied
def unsubscribe_browser(request: HttpRequest, payload: EndpointIn) -> Status[None]:
    with transaction.atomic():
        channel = (
            NotificationChannel.objects.select_for_update().filter(kind=ChannelKind.WEBPUSH).first()
        )
        if channel is not None:
            kept = [
                entry
                for entry in service.subscriptions(channel)
                if entry.get("endpoint") != payload.endpoint
            ]
            channel.config = {"subscriptions": kept}
            channel.save(update_fields=["config"])
    return Status(204, None)


@channels_router.delete("/webpush", response={204: None})
@demo_denied
def unsubscribe_everywhere(request: HttpRequest) -> Status[None]:
    NotificationChannel.objects.filter(kind=ChannelKind.WEBPUSH).delete()
    return Status(204, None)


@channels_router.post("/test", response={201: NotificationOut})
@demo_denied
def test_channels(request: HttpRequest) -> Status[Notification]:
    """One test message to every channel that is on."""
    if not any(channel.ready for channel in NotificationChannel.objects.all()):
        raise HttpError(409, "Turn a channel on first.")
    notification = service.notify(
        kind="test",
        dedupe_key=f"test:{timezone.now().isoformat()}",
        title="A test from job-seeker",
        body="If this arrived, reminders will too (outside your quiet hours).",
        link="/notifications",
    )
    if notification is None:
        raise HttpError(409, "Try again in a moment.")
    user_id = current_user_id()
    transaction.on_commit(lambda: deliver_user.delay(user_id), robust=True)
    return Status(201, notification)
