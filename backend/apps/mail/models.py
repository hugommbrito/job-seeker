"""Email reading: the mailboxes a person connected.

A mailbox is read, never written: it is opened read-only and messages are fetched without being
marked as seen (``apps.mail.reader``). Its password is sealed (``apps.mail.sealing``); the row
holds only what the person may see again.
"""

from __future__ import annotations

from typing import ClassVar

from django.db import models

from apps.mail.providers import PROVIDERS
from apps.tenancy.models import TenantModel


class AccountStatus(models.TextChoices):
    # Stored and waiting for the mail reader's first login.
    CONNECTING = "connecting", "Connecting"
    CONNECTED = "connected", "Connected"
    # The last attempt failed; ``last_error`` says why. Polling goes on, less often.
    FAILED = "failed", "Failed"


# Why the last attempt failed, in words a person can act on. Codes only: a server's own error
# text can quote the login, and is never stored.
ACCOUNT_ERRORS = {
    "auth_failed": "The server refused the address or the app password.",
    "unreachable": "The mail server could not be reached.",
    "tls": "The mail server's certificate did not check out.",
    "host_refused": "That mail server is not one this app connects to.",
    "folder_missing": "A folder to read does not exist in this mailbox.",
    "not_set_up": "The mail reader has no key to open the password with.",
    "does_not_open": "The password was sealed with a key this server no longer has. Enter it "
    "again.",
    "protocol": "The mail server answered in a way this app does not understand.",
}


class MailAccount(TenantModel):
    provider = models.CharField(max_length=16, choices=[(k, p.label) for k, p in PROVIDERS.items()])
    # Shown to the person. The login itself is inside the sealed credential.
    address = models.EmailField(max_length=254)
    sealed_credential = models.BinaryField()
    # Folders read, by their name on the server.
    folders = models.JSONField(default=list)
    status = models.CharField(
        max_length=16, choices=AccountStatus.choices, default=AccountStatus.CONNECTING
    )
    last_error = models.CharField(max_length=32, blank=True, default="")
    # The first successful login, and the latest attempt of any kind.
    connected_at = models.DateTimeField(null=True, blank=True)
    checked_at = models.DateTimeField(null=True, blank=True)
    # When the mail reader should look again. Empty means now. In the database, not in the
    # scheduler, because the scheduler forgets everything at each deploy.
    next_poll_at = models.DateTimeField(null=True, blank=True)
    # When the look back over the last 90 days finished. Empty until it has.
    backfill_done_at = models.DateTimeField(null=True, blank=True)
    # Per folder: {"uidvalidity": int, "last_uid": int}. A new uidvalidity starts it over.
    cursor = models.JSONField(default=dict, blank=True)
    # Opt-in: also look at the headers of other senders for ones that seem to be about jobs.
    suggest_senders = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=models.Q(provider__in=list(PROVIDERS)), name="mail_account_provider_valid"
            ),
            models.CheckConstraint(
                condition=models.Q(status__in=AccountStatus.values),
                name="mail_account_status_valid",
            ),
            models.UniqueConstraint(fields=["user", "address"], name="mail_account_once"),
        ]

    def __str__(self) -> str:
        # Not the address: this ends up in logs.
        return f"mail account {self.pk}"
