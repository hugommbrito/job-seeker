"""Mailbox credentials, sealed so that only the mail reader can open them.

An app password opens the whole mailbox, so it is never stored as it was typed. The api seals
it with the public half of a key pair (a libsodium sealed box: anyone with the public key can
seal, only the private key opens) and keeps nothing else. The private key is a file mounted
into the mail reader alone (ADR 0038); every other service, the api included, could not open a
credential even if it tried. ``apps.mail.checks`` refuses to start a service that holds it
when it should not.

What is sealed is the whole login, host included, so the mail reader connects with the values the
person gave and nothing a row of the database says.
"""

from __future__ import annotations

import base64
import binascii
import os
from pathlib import Path

import pydantic
from django.conf import settings
from nacl.exceptions import CryptoError
from nacl.public import PrivateKey, PublicKey, SealedBox

# The service the private key is meant for (infra/entrypoint.sh sets SERVICE_NAME).
MAIL_READER = "mail-reader"


class Credential(pydantic.BaseModel):
    model_config = pydantic.ConfigDict(frozen=True, extra="forbid")

    host: str
    port: int
    username: str
    password: str

    def __repr__(self) -> str:
        # Never the password, wherever this ends up.
        return f"Credential(host={self.host!r}, port={self.port})"

    __str__ = __repr__


class SealingError(Exception):
    """A key is missing or wrong, or a sealed credential does not open."""


def _key_bytes(text: str) -> bytes:
    try:
        raw = base64.b64decode(text.strip(), validate=True)
    except (binascii.Error, ValueError) as error:
        raise SealingError("not_base64") from error
    if len(raw) != 32:
        raise SealingError("wrong_length")
    return raw


def public_key() -> PublicKey | None:
    """The key the api seals with, or None when email reading is not set up."""
    text = settings.MAIL_SEAL_PUBLIC_KEY
    return PublicKey(_key_bytes(text)) if text else None


def _private_key_text() -> str:
    # Read when a credential is opened, from the file only: a variable would be given to every
    # service (ADR 0013), and the checks refuse to start with one.
    path = os.environ.get("MAIL_SEAL_PRIVATE_KEY_FILE", "").strip()
    if not path:
        return ""
    try:
        return Path(path).read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def private_key() -> PrivateKey | None:
    text = _private_key_text()
    return PrivateKey(_key_bytes(text)) if text else None


def encode_key(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


def seal(credential: Credential, key: PublicKey) -> bytes:
    return SealedBox(key).encrypt(credential.model_dump_json().encode("utf-8"))


def unseal(blob: bytes, key: PrivateKey) -> Credential:
    try:
        plain = SealedBox(key).decrypt(bytes(blob))
    except CryptoError as error:
        # Sealed with another key pair: the pair was replaced after this was stored.
        raise SealingError("does_not_open") from error
    try:
        return Credential.model_validate_json(plain)
    except pydantic.ValidationError as error:
        raise SealingError("not_a_credential") from error
