"""Refuse to start a service that holds the mail sealing key when it should not.

The private key opens every stored mailbox password. It belongs to the mail reader alone, as a
mounted file (ADR 0038). Set as a Coolify variable it would be handed to every service (ADR
0013), the api included; mounted into another service it would be one more place to steal it
from. Either is refused here, at start, rather than discovered later.
"""

from __future__ import annotations

import os
from collections.abc import Sequence
from typing import Any

from django.apps import AppConfig
from django.conf import settings
from django.core.checks import CheckMessage, Error, register

from apps.mail import sealing


def key_problems(environ: dict[str, str], service_name: str) -> list[CheckMessage]:
    errors: list[CheckMessage] = []
    if environ.get("MAIL_SEAL_PRIVATE_KEY", "").strip():
        errors.append(
            Error(
                "MAIL_SEAL_PRIVATE_KEY is set as a variable, which every service receives.",
                hint="Remove the variable and mount the key as a file into mail-reader alone.",
                id="mail.E001",
            )
        )
    if environ.get("MAIL_SEAL_PRIVATE_KEY_FILE", "").strip() and service_name != (
        sealing.MAIL_READER
    ):
        errors.append(
            Error(
                f"The mail sealing key is mounted into {service_name!r}; only the mail reader "
                "may hold it.",
                hint="Mount the key file into mail-reader alone.",
                id="mail.E002",
            )
        )
    return errors


def pair_problems() -> list[CheckMessage]:
    """In the mail reader: the key it holds must open what the api seals."""
    try:
        private, public = sealing.private_key(), sealing.public_key()
    except sealing.SealingError as error:
        return [
            Error(
                f"A mail sealing key is not a base64 key of 32 bytes ({error}).",
                hint="Make the pair again as the runbook says (section 11.1).",
                id="mail.E003",
            )
        ]
    if private is not None and public is not None and private.public_key != public:
        return [
            Error(
                "MAIL_SEAL_PUBLIC_KEY is not the public half of the mail reader's key, so no "
                "stored password would open.",
                hint="Set MAIL_SEAL_PUBLIC_KEY to what `manage.py mail_key` prints here.",
                id="mail.E004",
            )
        ]
    return []


@register()
def check_sealing_key(
    *, app_configs: Sequence[AppConfig] | None, **kwargs: Any
) -> list[CheckMessage]:
    errors = key_problems(dict(os.environ), settings.SERVICE_NAME)
    if settings.SERVICE_NAME == sealing.MAIL_READER:
        errors += pair_problems()
    return errors
