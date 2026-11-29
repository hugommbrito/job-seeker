"""Web push: the encryption and the signature, held to the standards' own examples."""

from __future__ import annotations

import json

import httpx2
import pytest
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from django.core.management import call_command

from apps.notifications import webpush
from apps.notifications.webpush import b64u, unb64u

# The worked example of RFC 8291, section 5 and appendix A.
PLAINTEXT = b"When I grow up, I want to be a watermelon"
AUTH_SECRET = "BTBZMqHH6r4Tts7J_aSIgg"
UA_PRIVATE = "q1dXpw3UpT5VOmu_cf_v6ih07Aems3njxI-JWgLcM94"
UA_PUBLIC = (
    "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4"
)
AS_PRIVATE = "yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"
SALT = "DGv6ra1nlYgDCS1FRnbzlw"
EXPECTED_HEADER = (
    "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS"
    "6TlzAC8wEqKK6PBru3jl7A8"
)
EXPECTED_CIPHERTEXT = (
    "8pfeW0KbunFT06SuDKoJH9Ql87S1QUrdirN6GcG7sFz1y1sqLgVi1VhjVkHsUoEsbI_0LpXMuGvnzQ"
)

ENDPOINT = "https://fcm.googleapis.com/fcm/send/an-example-subscription"


def _private(text: str) -> ec.EllipticCurvePrivateKey:
    return webpush.private_key_from(text)


def test_the_standards_own_example_is_reproduced_octet_for_octet():
    body = webpush.encrypt(
        PLAINTEXT,
        unb64u(UA_PUBLIC),
        unb64u(AUTH_SECRET),
        sender=_private(AS_PRIVATE),
        salt=unb64u(SALT),
    )
    assert b64u(body[:86]) == EXPECTED_HEADER
    assert b64u(body[86:]) == EXPECTED_CIPHERTEXT


def _open(body: bytes, receiver: ec.EllipticCurvePrivateKey, auth: bytes) -> bytes:
    """What a browser does with a push message: the other half, written from the standard."""
    salt, size, key_length = body[:16], body[16:20], body[20]
    as_public = body[21 : 21 + key_length]
    assert (int.from_bytes(size, "big"), key_length) == (4096, 65)
    ua_public = webpush._public_bytes(receiver)
    shared = receiver.exchange(ec.ECDH(), webpush._point(as_public))
    keying = webpush._derive(32, auth, b"WebPush: info\x00" + ua_public + as_public, shared)
    key = webpush._derive(16, salt, b"Content-Encoding: aes128gcm\x00", keying)
    nonce = webpush._derive(12, salt, b"Content-Encoding: nonce\x00", keying)
    opened = AESGCM(key).decrypt(nonce, body[21 + key_length :], None)
    assert opened.endswith(b"\x02")
    return opened[:-1]


def test_every_message_has_its_own_key_and_salt_and_only_the_browser_can_open_it():
    receiver = ec.generate_private_key(ec.SECP256R1())
    auth = b"0123456789abcdef"
    first = webpush.encrypt(b"hello", webpush._public_bytes(receiver), auth)
    second = webpush.encrypt(b"hello", webpush._public_bytes(receiver), auth)
    assert first != second
    assert _open(first, receiver, auth) == _open(second, receiver, auth) == b"hello"
    with pytest.raises(InvalidTag):
        _open(first, ec.generate_private_key(ec.SECP256R1()), auth)
    with pytest.raises(ValueError, match="too long"):
        webpush.encrypt(b"x" * 3994, webpush._public_bytes(receiver), auth)


def test_a_push_is_signed_for_the_one_service_it_goes_to():
    key = _private(AS_PRIVATE)
    header = webpush.authorization(ENDPOINT, key, "mailto:owner@example.test", now=1_800_000_000)
    scheme, token, public = header.replace(",", "").split()
    assert scheme == "vapid"
    assert public == "k=" + webpush.public_key_of(key)
    head, claims, signature = token.removeprefix("t=").split(".")
    assert json.loads(unb64u(head)) == {"typ": "JWT", "alg": "ES256"}
    assert json.loads(unb64u(claims)) == {
        "aud": "https://fcm.googleapis.com",
        "exp": 1_800_000_000 + 12 * 3600,
        "sub": "mailto:owner@example.test",
    }
    raw = unb64u(signature)
    assert len(raw) == 64
    der = encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big"))
    key.public_key().verify(der, f"{head}.{claims}".encode(), ec.ECDSA(hashes.SHA256()))


def _subscription(receiver=None, endpoint=ENDPOINT):
    receiver = receiver or ec.generate_private_key(ec.SECP256R1())
    return webpush.checked(endpoint, b64u(webpush._public_bytes(receiver)), b64u(b"s" * 16))


@pytest.mark.parametrize(
    "endpoint",
    [
        "http://fcm.googleapis.com/fcm/send/x",
        "https://fcm.googleapis.com:8443/fcm/send/x",
        "https://user@fcm.googleapis.com/fcm/send/x",
        "https://fcm.googleapis.com.example.test/fcm/send/x",
        "https://examplefcm.googleapis.com.evil.test/x",
        "https://127.0.0.1/x",
        "https://localhost/x",
        "https://litellm:4000/x",
        "not an address",
    ],
)
def test_a_subscription_may_only_name_a_push_service(endpoint):
    assert not webpush.allowed_endpoint(endpoint)
    with pytest.raises(webpush.BadSubscription, match="endpoint"):
        _subscription(endpoint=endpoint)


def test_a_subscription_needs_a_real_key_and_a_secret_of_the_right_size():
    for known in (
        ENDPOINT,
        "https://updates.push.services.mozilla.com/wpush/v2/abc",
        "https://web.push.apple.com/abc",
        "https://wns2-by3p.notify.windows.com/w/?token=abc",
    ):
        assert webpush.allowed_endpoint(known)
    good = b64u(webpush._public_bytes(ec.generate_private_key(ec.SECP256R1())))
    for p256dh, auth in (
        (good, b64u(b"short")),
        (b64u(b"\x04" + b"\x00" * 64), b64u(b"s" * 16)),  # not a point on the curve
        (b64u(b"x" * 10), b64u(b"s" * 16)),
        ("***", b64u(b"s" * 16)),
    ):
        with pytest.raises(webpush.BadSubscription, match="keys"):
            webpush.checked(ENDPOINT, p256dh, auth)


def _pusher(handler):
    return webpush.WebPusher(
        _private(AS_PRIVATE),
        "mailto:owner@example.test",
        httpx2.Client(transport=httpx2.MockTransport(handler)),
    )


def test_a_push_goes_out_encrypted_signed_and_without_following_anything():
    receiver = ec.generate_private_key(ec.SECP256R1())
    seen = []

    def handler(request):
        seen.append(request)
        return httpx2.Response(201)

    result = _pusher(handler).send(_subscription(receiver), b'{"title": "Hello"}')
    assert result.ok
    (request,) = seen
    assert str(request.url) == ENDPOINT
    assert request.headers["Content-Encoding"] == "aes128gcm"
    assert request.headers["TTL"] == "86400"
    assert request.headers["Authorization"].startswith("vapid t=")
    assert request.headers["User-Agent"].startswith("job-seeker/")
    assert b"Hello" not in request.content
    assert _open(request.content, receiver, b"s" * 16) == b'{"title": "Hello"}'


def test_what_a_push_service_answers_becomes_a_short_reason():
    def answering(status):
        return _pusher(lambda _request: httpx2.Response(status, headers={"Location": "https://x"}))

    assert answering(410).send(_subscription(), b"{}").error == "gone"
    assert answering(404).send(_subscription(), b"{}").error == "gone"
    assert answering(429).send(_subscription(), b"{}").error == "http_429"
    # A redirect is an answer like any other: it is not followed.
    assert answering(307).send(_subscription(), b"{}").error == "http_307"

    def unreachable(_request):
        raise httpx2.ConnectError("no route")

    assert _pusher(unreachable).send(_subscription(), b"{}").error == "network"

    # A stored subscription that names somewhere else is never sent to.
    def never(_request):
        raise AssertionError("no request was expected")

    moved = {**_subscription(), "endpoint": "https://127.0.0.1/x"}
    assert _pusher(never).send(moved, b"{}").error == "gone"


def test_a_key_pair_that_is_half_set_or_mismatched_is_not_mistaken_for_off(settings, monkeypatch):
    monkeypatch.delenv("VAPID_PRIVATE_KEY", raising=False)
    settings.VAPID_PUBLIC_KEY, settings.VAPID_SUBJECT = "", ""
    assert webpush.get_pusher() is None

    private, public = webpush.new_key_pair()
    monkeypatch.setenv("VAPID_PRIVATE_KEY", private)
    with pytest.raises(webpush.Misconfigured, match="half_set"):
        webpush.get_pusher()
    settings.VAPID_PUBLIC_KEY = webpush.new_key_pair()[1]
    with pytest.raises(webpush.Misconfigured, match="not_a_pair"):
        webpush.get_pusher()
    settings.VAPID_PUBLIC_KEY = public
    with pytest.raises(webpush.Misconfigured, match="subject"):
        webpush.get_pusher()
    settings.VAPID_SUBJECT = "mailto:owner@example.test"
    assert isinstance(webpush.get_pusher(), webpush.WebPusher)
    monkeypatch.setenv("VAPID_PRIVATE_KEY", "not-a-key")
    with pytest.raises(webpush.Misconfigured, match="private_key"):
        webpush.get_pusher()


def test_the_command_prints_a_pair_that_is_one(capsys):
    call_command("vapid_key")
    lines = dict(line.split("=", 1) for line in capsys.readouterr().out.split())
    assert set(lines) == {"VAPID_PUBLIC_KEY", "VAPID_PRIVATE_KEY"}
    key = webpush.private_key_from(lines["VAPID_PRIVATE_KEY"])
    assert webpush.public_key_of(key) == lines["VAPID_PUBLIC_KEY"]
