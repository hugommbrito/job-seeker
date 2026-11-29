"""Email, as a channel: plain text, to the address the person signs in with.

Sent through the SMTP server the instance is given, with Django's own mail machinery. Off until
SMTP_HOST is set. A message is text only: a posting's title can appear in one, and text is
the one form in which nothing in it can become markup (project rule 6).

Failures are recorded as a short reason. An address is never logged.
"""

from __future__ import annotations

import smtplib
from typing import Protocol

from django.conf import settings
from django.core.mail import EmailMessage

from apps.notifications.telegram import SendResult


class Mailer(Protocol):
    def send(self, to: str, subject: str, body: str) -> SendResult: ...


class SmtpMailer:
    def send(self, to: str, subject: str, body: str) -> SendResult:
        # A header is one line. Django refuses a line break in one; this never gets that far.
        message = EmailMessage(
            subject=" ".join(subject.split())[:200],
            body=body,
            from_email=settings.DEFAULT_FROM_EMAIL,
            to=[to],
        )
        try:
            message.send(fail_silently=False)
        except smtplib.SMTPRecipientsRefused:
            return SendResult(False, "refused")
        except smtplib.SMTPException, OSError:
            # The server is down, the login was refused, the connection timed out.
            return SendResult(False, "smtp")
        return SendResult(True)


def get_mailer() -> Mailer | None:
    return SmtpMailer() if settings.SMTP_HOST else None
