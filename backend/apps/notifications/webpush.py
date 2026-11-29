"""Web push: a message encrypted for one browser, handed to the push service that browser named.

Three standards, and nothing more than they ask for:

- RFC 8291 encrypts the message so that only the browser can read it. The push service in the
  middle (Google's, Mozilla's, Apple's) sees its size and when it was sent, never its words.
- RFC 8292 (VAPID) signs each request with this server's key, so that a push service can tell
  who is sending, and so that a subscription made for this server works for no other.
- RFC 8030 is the request itself.

The address a message is sent to comes from a browser, through a signed-in person. It is used
only if it is an https address on a push service this server knows (project rule 6: outbound
requests are guarded), and a redirect is never followed.

Failures are recorded as a short reason. The endpoint is a capability, like a token: it is
never logged.
"""

from __future__ import annotations

import base64
import json
import os
import struct
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urlsplit

import httpx2
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from django.conf import settings

from apps.notifications.telegram import SendResult

TIMEOUT_SECONDS = 10.0
# What one encrypted record may carry: 4096 octets, less the header, the tag and the delimiter.
MAX_PLAINTEXT = 3993
RECORD_SIZE = 4096
# How long a push service keeps a message for a browser that is offline, and how long one
# signature may be reused by whoever saw it.
TTL_SECONDS = 24 * 60 * 60
SIGNATURE_SECONDS = 12 * 60 * 60


def b64u(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def unb64u(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


class BadSubscription(ValueError):
    """What a browser sent is not a subscription this server can send to. Says why, in a word."""


def allowed_endpoint(endpoint: str) -> bool:
    """Whether the address is an https one on a push service this server sends to."""
    try:
        parts = urlsplit(endpoint)
        port = parts.port
    except ValueError:
        return False
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or port not in (None, 443) or parts.username or parts.password:
        return False
    return any(host == known or host.endswith("." + known) for known in settings.WEBPUSH_SERVICES)


def _point(public: bytes) -> ec.EllipticCurvePublicKey:
    return ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), public)


def checked(endpoint: str, p256dh: str, auth: str) -> dict[str, Any]:
    """A browser's subscription, validated: the stored shape, or ``BadSubscription``."""
    if len(endpoint) > 2000 or not allowed_endpoint(endpoint):
        raise BadSubscription("endpoint")
    try:
        public, secret = unb64u(p256dh), unb64u(auth)
        if len(public) != 65 or len(secret) != 16:
            raise ValueError
        _point(public)
    except ValueError as error:
        raise BadSubscription("keys") from error
    return {"endpoint": endpoint, "keys": {"p256dh": b64u(public), "auth": b64u(secret)}}


def _public_bytes(key: ec.EllipticCurvePrivateKey) -> bytes:
    return key.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )


def _derive(length: int, salt: bytes, info: bytes, secret: bytes) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=length, salt=salt, info=info).derive(secret)


def encrypt(
    plaintext: bytes,
    ua_public: bytes,
    auth_secret: bytes,
    *,
    sender: ec.EllipticCurvePrivateKey | None = None,
    salt: bytes | None = None,
) -> bytes:
    """The body of a push message (RFC 8291, section 3.4): one "aes128gcm" record.

    ``sender`` and ``salt`` are made fresh for every message. They are parameters only so that
    the standard's own worked example can be reproduced in a test.
    """
    if len(plaintext) > MAX_PLAINTEXT:
        raise ValueError("too long for one push message")
    sender = sender or ec.generate_private_key(ec.SECP256R1())
    salt = salt or os.urandom(16)
    as_public = _public_bytes(sender)
    shared = sender.exchange(ec.ECDH(), _point(ua_public))
    # The browser's own secret is mixed in, so that the push service, which sees both public
    # keys, still cannot derive the key.
    keying = _derive(32, auth_secret, b"WebPush: info\x00" + ua_public + as_public, shared)
    key = _derive(16, salt, b"Content-Encoding: aes128gcm\x00", keying)
    nonce = _derive(12, salt, b"Content-Encoding: nonce\x00", keying)
    # 0x02 closes the last record, and this is the only one.
    sealed = AESGCM(key).encrypt(nonce, plaintext + b"\x02", None)
    header = salt + struct.pack(">I", RECORD_SIZE) + bytes([len(as_public)]) + as_public
    return header + sealed


def private_key_from(text: str) -> ec.EllipticCurvePrivateKey:
    """A VAPID key as it is usually handed around: 32 octets, base64url."""
    raw = unb64u(text.strip())
    if len(raw) != 32:
        raise ValueError("not a P-256 private key")
    return ec.derive_private_key(int.from_bytes(raw, "big"), ec.SECP256R1())


def public_key_of(key: ec.EllipticCurvePrivateKey) -> str:
    """The key a browser is given to subscribe with."""
    return b64u(_public_bytes(key))


def new_key_pair() -> tuple[str, str]:
    """A fresh (private, public) pair, both base64url."""
    key = ec.generate_private_key(ec.SECP256R1())
    private = key.private_numbers().private_value.to_bytes(32, "big")
    return b64u(private), public_key_of(key)


def authorization(endpoint: str, key: ec.EllipticCurvePrivateKey, subject: str, now: int) -> str:
    """The VAPID header (RFC 8292): a short-lived token for this one push service, signed."""
    parts = urlsplit(endpoint)

    def part(value: dict[str, Any]) -> str:
        return b64u(json.dumps(value, separators=(",", ":")).encode())

    unsigned = (
        part({"typ": "JWT", "alg": "ES256"})
        + "."
        + part(
            {
                "aud": f"{parts.scheme}://{parts.netloc}",
                "exp": now + SIGNATURE_SECONDS,
                "sub": subject,
            }
        )
    )
    r, s = decode_dss_signature(key.sign(unsigned.encode(), ec.ECDSA(hashes.SHA256())))
    signature = b64u(r.to_bytes(32, "big") + s.to_bytes(32, "big"))
    return f"vapid t={unsigned}.{signature}, k={public_key_of(key)}"


class Pusher(Protocol):
    def send(self, subscription: dict[str, Any], payload: bytes) -> SendResult: ...


@dataclass
class WebPusher:
    key: ec.EllipticCurvePrivateKey
    subject: str
    http: httpx2.Client | None = None

    def send(self, subscription: dict[str, Any], payload: bytes) -> SendResult:
        try:
            stored = checked(
                subscription["endpoint"],
                subscription["keys"]["p256dh"],
                subscription["keys"]["auth"],
            )
        except BadSubscription, KeyError, TypeError:
            # Refused before anything is sent. Treated as gone: it will never work.
            return SendResult(False, "gone")
        keys = stored["keys"]
        body = encrypt(payload[:MAX_PLAINTEXT], unb64u(keys["p256dh"]), unb64u(keys["auth"]))
        http = self.http or httpx2.Client(timeout=TIMEOUT_SECONDS, follow_redirects=False)
        try:
            response = http.post(
                stored["endpoint"],
                content=body,
                headers={
                    "Authorization": authorization(
                        stored["endpoint"], self.key, self.subject, int(time.time())
                    ),
                    "Content-Encoding": "aes128gcm",
                    "Content-Type": "application/octet-stream",
                    "TTL": str(TTL_SECONDS),
                    "Urgency": "normal",
                    "User-Agent": settings.HTTP_USER_AGENT,
                },
            )
        except httpx2.HTTPError:
            return SendResult(False, "network")
        finally:
            if self.http is None:
                http.close()
        if response.status_code in (200, 201, 202):
            return SendResult(True)
        if response.status_code in (404, 410):
            # The browser unsubscribed, or the subscription expired. It will not come back.
            return SendResult(False, "gone")
        return SendResult(False, f"http_{response.status_code}")


def vapid_private_key() -> str | None:
    """From VAPID_PRIVATE_KEY or the file VAPID_PRIVATE_KEY_FILE names; None if neither."""
    value = os.environ.get("VAPID_PRIVATE_KEY", "").strip()
    if value:
        return value
    path = os.environ.get("VAPID_PRIVATE_KEY_FILE", "").strip()
    if path:
        try:
            return Path(path).read_text(encoding="utf-8").strip() or None
        except OSError:
            return None
    return None


class Misconfigured(Exception):
    """The key pair is half set, or its two halves are not a pair. Says which, in a word."""


def get_pusher() -> Pusher | None:
    """The sender, when web push is set up; None when it is not; ``Misconfigured`` when it is
    set up wrongly, which must not pass for "off"."""
    private, public = vapid_private_key(), settings.VAPID_PUBLIC_KEY
    if not private and not public:
        return None
    if not private or not public:
        raise Misconfigured("half_set")
    try:
        key = private_key_from(private)
    except ValueError as error:
        raise Misconfigured("private_key") from error
    if public_key_of(key) != public:
        # Browsers subscribed with the public key. Signed with another key, every push would
        # be refused, and each refusal would look like a browser that had unsubscribed.
        raise Misconfigured("not_a_pair")
    if not settings.VAPID_SUBJECT.startswith(("mailto:", "https://")):
        raise Misconfigured("subject")
    return WebPusher(key, settings.VAPID_SUBJECT)
