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


class FetchOutcome(models.TextChoices):
    STORED = "stored", "Stored"
    # Over the size limit: its headers are kept and its body was never fetched, so it is still
    # listed rather than dropped without a word.
    TOO_LARGE = "too_large", "Too large to read"


class MailMessage(TenantModel):
    """One message from a sender on the person's list. Its text is untrusted data."""

    # Kept when the mailbox is disconnected: what was read stays with what it was attached to.
    account = models.ForeignKey(
        MailAccount, null=True, blank=True, on_delete=models.SET_NULL, related_name="messages"
    )
    # Where it was found. The UID is valid only under that folder's uidvalidity.
    folder = models.CharField(max_length=100)
    uidvalidity = models.BigIntegerField()
    uid = models.BigIntegerField()
    # Its Message-ID, or a digest of its headers when it has none: a message is stored once,
    # whichever folder or run finds it again.
    message_key = models.CharField(max_length=500)
    from_address = models.CharField(max_length=254)
    from_name = models.CharField(max_length=200, blank=True, default="")
    subject = models.CharField(max_length=500, blank=True, default="")
    sent_at = models.DateTimeField(null=True, blank=True)
    # The entry of the sender list that let it in, and why that entry is on the list.
    admitted_by = models.CharField(max_length=254)
    admitted_because = models.CharField(max_length=16)
    # What the person's own provider found on arrival: {"by", "dkim", "spf", "dmarc"}.
    authentication = models.JSONField(default=dict, blank=True)
    text = models.TextField(blank=True, default="")
    truncated = models.BooleanField(default=False)
    size = models.PositiveIntegerField()
    outcome = models.CharField(max_length=16, choices=FetchOutcome.choices)
    fetched_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=models.Q(outcome__in=FetchOutcome.values),
                name="mail_message_outcome_valid",
            ),
            models.UniqueConstraint(fields=["user", "message_key"], name="mail_message_once"),
        ]
        indexes: ClassVar = [models.Index(fields=["user", "-sent_at"])]

    def __str__(self) -> str:
        # Not the sender or the subject: this ends up in logs.
        return f"mail message {self.pk}"


class MailMessageBlob(TenantModel):
    """The message as the server had it, kept to attach to an application when approved."""

    message = models.OneToOneField(MailMessage, on_delete=models.CASCADE, related_name="blob")
    raw = models.BinaryField()

    def __str__(self) -> str:
        return f"raw mail message {self.message_id}"


class MailKind(models.TextChoices):
    CONFIRMATION = "confirmation", "Application received"
    REJECTION = "rejection", "Rejection"
    INTERVIEW_INVITE = "interview_invite", "Interview invitation"
    TAKE_HOME = "take_home", "Take-home assignment"
    AVAILABILITY_REQUEST = "availability_request", "Asks for your availability"
    OFFER = "offer", "Offer"
    OTHER = "other", "Other"


class ReadingStatus(models.TextChoices):
    # Waiting for the model.
    PENDING = "pending", "Waiting"
    READ = "read", "Read"
    # No gateway, the day's allowance used, a refusal or an error: tried again later (rule 8).
    NOT_EVALUATED = "not_evaluated", "Not read yet"
    # Nothing to read: the message was too large to fetch. Shown for the person to handle.
    SKIPPED = "skipped", "Not read"


class Confidence(models.TextChoices):
    LOW = "low", "Low"
    MEDIUM = "medium", "Medium"
    HIGH = "high", "High"


class MailReading(TenantModel):
    """What the model said a message is, after code kept only what its quotes support."""

    message = models.OneToOneField(MailMessage, on_delete=models.CASCADE, related_name="reading")
    status = models.CharField(
        max_length=16, choices=ReadingStatus.choices, default=ReadingStatus.PENDING
    )
    # Why it was not read: a model call outcome, or "too_large".
    not_evaluated = models.CharField(max_length=32, blank=True, default="")
    prompt_version = models.CharField(max_length=32, blank=True, default="")
    llm_call_id = models.BigIntegerField(null=True, blank=True)
    kind = models.CharField(max_length=24, choices=MailKind.choices, blank=True, default="")
    # The message's own words for each finding, copied exactly. Empty when nothing supports one.
    kind_quote = models.TextField(blank=True, default="")
    company = models.CharField(max_length=200, blank=True, default="")
    company_quote = models.TextField(blank=True, default="")
    role = models.CharField(max_length=300, blank=True, default="")
    role_quote = models.TextField(blank=True, default="")
    # [{"date": "YYYY-MM-DD", "time": "HH:MM" | null, "timezone": str | null, "quote": str}]
    dates = models.JSONField(default=list, blank=True)
    confidence = models.CharField(max_length=8, choices=Confidence.choices, blank=True, default="")
    # The findings code dropped because their quotes were not in the message.
    issues = models.JSONField(default=list, blank=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    read_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=models.Q(status__in=ReadingStatus.values),
                name="mail_reading_status_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(kind__in=[*MailKind.values, ""]),
                name="mail_reading_kind_valid",
            ),
            # A message is read as one kind or not read at all.
            models.CheckConstraint(
                condition=~models.Q(status="read") | ~models.Q(kind=""),
                name="mail_reading_read_has_a_kind",
            ),
        ]

    def __str__(self) -> str:
        return f"reading of mail message {self.message_id}"


class LinkState(models.TextChoices):
    # One application stands out from the others.
    MATCHED = "matched", "One application"
    # Several fit about as well: the person picks.
    AMBIGUOUS = "ambiguous", "Several applications"
    # None fits: a new card is proposed, which covers applications made outside the app.
    NONE = "none", "No application"


class ProposalStatus(models.TextChoices):
    PENDING = "pending", "Waiting for you"
    APPROVED = "approved", "Approved"
    DISMISSED = "dismissed", "Dismissed"


class MailProposal(TenantModel):
    """What a message would change, waiting for the person. Nothing changes until approved."""

    message = models.OneToOneField(MailMessage, on_delete=models.CASCADE, related_name="proposal")
    link = models.CharField(max_length=16, choices=LinkState.choices)
    # The application it is about, when one stands out. Kept null when that card is deleted.
    application = models.ForeignKey(
        "applications.Application",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="mail_proposals",
    )
    # The applications that fit, best first: [{"application_id", "score", "why"}].
    candidates = models.JSONField(default=list, blank=True)
    # What the kind of message asks for: a stage to reach, or an outcome. Both empty: the email
    # is only attached.
    target_stage = models.CharField(max_length=16, blank=True, default="")
    target_outcome = models.CharField(max_length=16, blank=True, default="")
    status = models.CharField(
        max_length=16, choices=ProposalStatus.choices, default=ProposalStatus.PENDING
    )
    decided_at = models.DateTimeField(null=True, blank=True)
    # What approving did: {"application_id", "created", "stage", "outcome", "interview_on",
    # "document_id"}.
    result = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=models.Q(link__in=LinkState.values), name="mail_proposal_link_valid"
            ),
            models.CheckConstraint(
                condition=models.Q(status__in=ProposalStatus.values),
                name="mail_proposal_status_valid",
            ),
        ]
        indexes: ClassVar = [models.Index(fields=["user", "status", "-created_at"])]

    def __str__(self) -> str:
        return f"mail proposal {self.pk}"


class SenderStatus(models.TextChoices):
    # Found by the opt-in pass over headers, waiting for the person.
    SUGGESTED = "suggested", "Suggested"
    # Read from now on, its last 90 days included.
    APPROVED = "approved", "Approved"
    # Never read, and never suggested again.
    DECLINED = "declined", "Declined"


class MailSender(TenantModel):
    """A sender the person decided about: one suggested by the header pass, or added by hand."""

    # A domain (its subdomains included) or one exact address, in lower case.
    value = models.CharField(max_length=254)
    status = models.CharField(max_length=16, choices=SenderStatus.choices)
    # True when the person typed it rather than approving a suggestion.
    added_by_hand = models.BooleanField(default=False)
    # Why it was suggested: how many messages matched the rules, and up to three of their
    # subjects (untrusted text, shown as text).
    matched = models.PositiveIntegerField(default=0)
    subjects = models.JSONField(default=list, blank=True)
    last_seen_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=models.Q(status__in=SenderStatus.values),
                name="mail_sender_status_valid",
            ),
            models.UniqueConstraint(fields=["user", "value"], name="mail_sender_once"),
        ]

    def __str__(self) -> str:
        # Not the address: this ends up in logs.
        return f"mail sender {self.pk}"
