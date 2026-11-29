"""Email and browser notifications: two more ways the same notification reaches a person."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from django.core import mail

from apps.accounts.models import Role
from apps.notifications import service, tasks, webpush
from apps.notifications.email import SmtpMailer, get_mailer
from apps.notifications.models import ChannelKind, Delivery, NotificationChannel
from apps.notifications.service import Senders
from apps.notifications.webpush import b64u
from apps.tenancy.context import tenant_context
from tests.fakes import FakeBot, FakeMailer, FakePusher

pytestmark = pytest.mark.django_db

JSON = "application/json"
NOON_IN_TORONTO = datetime(2026, 11, 24, 17, 0, tzinfo=UTC)
MIDNIGHT_IN_TORONTO = datetime(2026, 11, 25, 5, 0, tzinfo=UTC)


@pytest.fixture
def member(make_user):
    return make_user()


@pytest.fixture
def client(member, client_for):
    return client_for(member)


@pytest.fixture
def configured(settings):
    settings.SMTP_HOST = "smtp.example.test"
    settings.VAPID_PUBLIC_KEY = webpush.new_key_pair()[1]
    settings.APP_BASE_URL = "https://jobs.example.org"


def _browser(name="one", host="fcm.googleapis.com"):
    key = ec.generate_private_key(ec.SECP256R1())
    return {
        "endpoint": f"https://{host}/fcm/send/{name}",
        "keys": {"p256dh": b64u(webpush._public_bytes(key)), "auth": b64u(b"s" * 16)},
    }


def _subscribe(client, **browser):
    return client.post(
        "/api/channels/webpush/subscriptions", data=_browser(**browser), content_type=JSON
    )


def _email(client, enabled):
    return client.put("/api/channels/email", data={"enabled": enabled}, content_type=JSON)


def _unsubscribe(client, body):
    return client.post("/api/channels/webpush/unsubscribe", data=body, content_type=JSON)


def _notify(member, key="k1"):
    with tenant_context(member.pk):
        return service.notify(
            kind="x", dedupe_key=key, title="Follow up", body="Example Corp", link="/applications/1"
        )


def _statuses(member):
    with tenant_context(member.pk):
        return sorted(Delivery.objects.values_list("channel__kind", "status", "last_error"))


def test_nothing_is_offered_until_the_server_can_send(client):
    channels = client.get("/api/channels").json()
    assert channels["email"] == {"available": False, "enabled": False}
    assert channels["webpush"] == {
        "available": False,
        "public_key": "",
        "enabled": False,
        "devices": 0,
    }
    assert _email(client, True).status_code == 409
    assert _subscribe(client).status_code == 409
    assert client.post("/api/channels/test").status_code == 409
    assert get_mailer() is None


def test_email_is_switched_on_and_goes_to_the_address_the_person_signs_in_with(
    client,
    member,
    configured,
):
    assert _email(client, True).status_code == 204
    assert client.get("/api/channels").json()["email"] == {"available": True, "enabled": True}
    _notify(member)
    mailer = FakeMailer()
    counts = service.deliver_pending(member.pk, Senders(mailer=mailer), NOON_IN_TORONTO)
    assert counts == {"sent": 1, "failed": 0, "waiting": 0}
    # The title is the subject; the body does not repeat it, and ends with where to look.
    assert mailer.sent == [
        (member.email, "Follow up", "Example Corp\n\nhttps://jobs.example.org/applications/1")
    ]

    # Switched off, it gets nothing more, and switching it on again needs no linking.
    assert _email(client, False).status_code == 204
    _notify(member, "k2")
    assert service.deliver_pending(member.pk, Senders(mailer=mailer), NOON_IN_TORONTO)["sent"] == 0
    assert len(mailer.sent) == 1
    assert _email(client, True).status_code == 204
    assert client.get("/api/channels").json()["email"]["enabled"] is True


def test_the_real_mailer_writes_a_plain_message_and_reports_a_failure_in_a_word(
    settings,
    monkeypatch,
):
    settings.SMTP_HOST = "smtp.example.test"
    assert isinstance(get_mailer(), SmtpMailer)
    result = SmtpMailer().send("person@example.test", "Follow up\nBcc: other@example.test", "Hi")
    assert result.ok
    (message,) = mail.outbox
    assert (message.to, message.body) == (["person@example.test"], "Hi")
    # A subject is one line: nothing in a title can add a header.
    assert message.subject == "Follow up Bcc: other@example.test"
    assert message.content_subtype == "plain", "text only"

    def refuse(self, fail_silently=False, **_kwargs):
        raise OSError("connection refused")

    monkeypatch.setattr("django.core.mail.EmailMessage.send", refuse)
    assert SmtpMailer().send("person@example.test", "x", "y").error == "smtp"


def test_a_browser_subscribes_and_gets_the_message_as_data(client, member, configured):
    assert _subscribe(client, name="laptop").status_code == 204
    assert _subscribe(client, name="phone", host="web.push.apple.com").status_code == 204
    # The same browser again replaces its own entry.
    assert _subscribe(client, name="laptop").status_code == 204
    channels = client.get("/api/channels").json()["webpush"]
    assert (channels["enabled"], channels["devices"]) == (True, 2)
    assert channels["public_key"]

    _notify(member)
    pusher = FakePusher()
    counts = service.deliver_pending(member.pk, Senders(pusher=pusher), NOON_IN_TORONTO)
    assert counts == {"sent": 1, "failed": 0, "waiting": 0}
    message = {"title": "Follow up", "body": "Example Corp", "link": "/applications/1"}
    assert sorted(pusher.sent, key=lambda sent: sent[0]) == [
        ("https://fcm.googleapis.com/fcm/send/laptop", message),
        ("https://web.push.apple.com/fcm/send/phone", message),
    ]


def test_a_subscription_may_only_name_a_push_service_and_only_a_few_browsers(
    client,
    member,
    configured,
):
    for host in ("127.0.0.1", "litellm", "push.example.test", "fcm.googleapis.com.example.test"):
        refused = _subscribe(client, host=host)
        assert refused.status_code == 422, host
        assert "not one this server sends to" in refused.json()["detail"]
    bad_key = {**_browser(), "keys": {"p256dh": "AAAA", "auth": "AAAA"}}
    assert (
        client.post(
            "/api/channels/webpush/subscriptions", data=bad_key, content_type=JSON
        ).status_code
        == 422
    )
    with tenant_context(member.pk):
        assert not NotificationChannel.objects.exists()

    for number in range(5):
        assert _subscribe(client, name=f"b{number}").status_code == 204
    assert _subscribe(client, name="one-too-many").status_code == 409
    assert client.get("/api/channels").json()["webpush"]["devices"] == 5


def test_a_browser_that_is_gone_is_forgotten_and_the_last_one_switches_the_channel_off(
    client,
    member,
    configured,
):
    _subscribe(client, name="laptop")
    _subscribe(client, name="phone")
    laptop = "https://fcm.googleapis.com/fcm/send/laptop"
    phone = "https://fcm.googleapis.com/fcm/send/phone"
    pusher = FakePusher(gone={laptop})

    _notify(member)
    # One browser still got it: sent, and the dead one is dropped.
    assert service.deliver_pending(member.pk, Senders(pusher=pusher), NOON_IN_TORONTO)["sent"] == 1
    assert client.get("/api/channels").json()["webpush"]["devices"] == 1

    pusher.gone.add(phone)
    _notify(member, "k2")
    counts = service.deliver_pending(member.pk, Senders(pusher=pusher), NOON_IN_TORONTO)
    assert counts == {"sent": 0, "failed": 1, "waiting": 0}
    after = client.get("/api/channels").json()["webpush"]
    assert (after["enabled"], after["devices"]) == (False, 0)
    # The notification itself is still in the app.
    assert client.get("/api/notifications").json()["unread"] == 2
    # Subscribing again switches it back on.
    assert _subscribe(client, name="laptop").status_code == 204
    assert client.get("/api/channels").json()["webpush"]["enabled"] is True


def test_a_browser_can_be_turned_off_alone_or_all_at_once(client, member, configured):
    _subscribe(client, name="laptop")
    _subscribe(client, name="phone")
    gone = {"endpoint": "https://fcm.googleapis.com/fcm/send/laptop"}
    assert _unsubscribe(client, gone).status_code == 204
    assert client.get("/api/channels").json()["webpush"]["devices"] == 1
    assert client.delete("/api/channels/webpush").status_code == 204
    assert client.get("/api/channels").json()["webpush"]["devices"] == 0
    # Nothing to turn off is not an error.
    assert _unsubscribe(client, gone).status_code == 204


def test_each_channel_is_sent_on_its_own_and_one_failing_holds_nothing_else_up(
    client,
    member,
    configured,
):
    _email(client, True)
    _subscribe(client)
    _notify(member)

    # No sender for either yet: both wait, and nothing is lost.
    assert service.deliver_pending(member.pk, Senders(), NOON_IN_TORONTO)["waiting"] == 2
    assert service.deliver_pending(member.pk, None, NOON_IN_TORONTO)["waiting"] == 2
    assert service.deliver_pending(member.pk, Senders(bot=FakeBot()), NOON_IN_TORONTO) == {
        "sent": 0,
        "failed": 0,
        "waiting": 2,
    }
    # The mail server is down; the browser still gets its push.
    mailer, pusher = FakeMailer(fail_with="smtp"), FakePusher()
    both = Senders(mailer=mailer, pusher=pusher)
    assert service.deliver_pending(member.pk, both, NOON_IN_TORONTO) == {
        "sent": 1,
        "failed": 0,
        "waiting": 1,
    }
    assert _statuses(member) == [("email", "pending", "smtp"), ("webpush", "sent", "")]
    # Quiet hours hold every channel.
    mailer.fail_with = None
    assert service.deliver_pending(member.pk, both, MIDNIGHT_IN_TORONTO)["waiting"] == 1
    assert service.deliver_pending(member.pk, both, NOON_IN_TORONTO)["sent"] == 1
    assert len(mailer.sent) == 1


def test_one_test_message_goes_to_every_channel_that_is_on(
    client,
    member,
    configured,
    monkeypatch,
    django_capture_on_commit_callbacks,
):
    mailer, pusher = FakeMailer(), FakePusher()
    monkeypatch.setattr(tasks, "get_mailer", lambda: mailer)
    monkeypatch.setattr(tasks, "get_pusher", lambda: pusher)
    monkeypatch.setattr(tasks, "get_bot", lambda: None)
    monkeypatch.setattr(service, "in_quiet_hours", lambda *_args: False)
    _email(client, True)
    _subscribe(client)
    with django_capture_on_commit_callbacks(execute=True):
        assert client.post("/api/channels/test").status_code == 201
    assert [subject for _to, subject, _body in mailer.sent] == ["A test from job-seeker"]
    assert [message["title"] for _endpoint, message in pusher.sent] == ["A test from job-seeker"]


def test_a_key_pair_set_up_wrongly_is_said_in_the_runs_counts_and_stops_nothing_else(
    client,
    member,
    configured,
    monkeypatch,
):
    # A public key with no private key beside it: half set.
    monkeypatch.delenv("VAPID_PRIVATE_KEY", raising=False)
    mailer = FakeMailer()
    monkeypatch.setattr(tasks, "get_mailer", lambda: mailer)
    monkeypatch.setattr(tasks, "get_bot", lambda: None)
    monkeypatch.setattr(service, "in_quiet_hours", lambda *_args: False)
    _email(client, True)
    _subscribe(client)
    _notify(member)
    counts: dict[str, int] = {}
    available = tasks.senders(counts)
    assert counts == {"webpush_misconfigured": 1}
    assert available.pusher is None
    assert service.deliver_pending(member.pk, available, NOON_IN_TORONTO) == {
        "sent": 1,
        "failed": 0,
        "waiting": 1,
    }


def test_channels_are_nobody_elses_and_the_guest_turns_nothing_on(
    client,
    member,
    configured,
    make_user,
    client_for,
):
    _email(client, True)
    _subscribe(client)
    other = client_for(make_user())
    seen = other.get("/api/channels").json()
    assert (seen["email"]["enabled"], seen["webpush"]["devices"]) == (False, 0)
    assert other.delete("/api/channels/webpush").status_code == 204
    assert client.get("/api/channels").json()["webpush"]["devices"] == 1

    guest = client_for(make_user(role=Role.DEMO))
    assert guest.get("/api/channels").status_code == 200
    assert _email(guest, True).status_code == 403
    assert _subscribe(guest).status_code == 403
    assert guest.post("/api/channels/test").status_code == 403
    with tenant_context(member.pk):
        kinds = set(NotificationChannel.objects.values_list("kind", flat=True))
    assert kinds == {ChannelKind.EMAIL, ChannelKind.WEBPUSH}
