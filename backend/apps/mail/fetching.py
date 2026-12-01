"""Fetching the messages of the senders on a person's list, in the mail reader.

Each run asks the server for the last 90 days of mail from those senders, checks each sender
exactly, and stores what it has not stored before. On a mailbox just connected that is the
backfill of the plan; afterwards the same search finds only what arrived since, plus anything
from a sender added to the list in the meantime (a new application, a company followed).

A run fetches at most ``BODIES_PER_RUN`` bodies and stops after ``RUN_SECONDS``; the rest waits
for the next run, a quarter of an hour later. Nothing is lost by stopping: the search is asked
again and what was stored is skipped.

Network calls happen outside the tenant context; each message is stored in a short tenant
context of its own between two calls to the server.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.mail import senders as sender_list
from apps.mail import suggesting
from apps.mail.accounts import opened, record_attempt
from apps.mail.models import FetchOutcome, MailAccount, MailMessage, MailMessageBlob
from apps.mail.parsing import Parsed, parse, parse_headers
from apps.mail.reader import Envelope, MailError
from apps.mail.senders import Sender
from apps.tenancy.context import tenant_context

LOOKBACK_DAYS = 90
BODIES_PER_RUN = 100
# Under the task's soft limit of four minutes, with room for the last message.
RUN_SECONDS = 150
# The header lines fetched before deciding whether to fetch the body.
ENVELOPE_FIELDS = ("FROM", "SUBJECT", "DATE", "MESSAGE-ID", "AUTHENTICATION-RESULTS")
# UIDs a run looked at and left (a sender that only looked like one on the list, a message
# already stored from another folder), kept per folder so the next run does not fetch their
# headers again. The newest are kept; an older one is only looked at once more.
PASSED_KEPT = 2000


@dataclass
class _Work:
    sealed: bytes
    folders: list[str]
    senders: list[Sender]
    cursor: dict[str, Any]
    # (folder, uidvalidity) -> UIDs stored from it.
    stored_uids: dict[tuple[str, int], set[int]]
    stored_keys: set[str]
    # The opt-in pass over other senders' headers, and the mailbox's own address, which it skips.
    suggest: bool
    address: str
    counts: dict[str, int] = field(
        default_factory=lambda: {"stored": 0, "too_large": 0, "passed_over": 0, "already_had": 0}
    )
    suggested: dict[str, suggesting.Evidence] = field(default_factory=dict)


def due(user_id: int, now: datetime) -> list[int]:
    """The person's mailboxes to look at now: never tried, or past their wait after a failure."""
    with tenant_context(user_id):
        return list(
            MailAccount.objects.filter(next_poll_at__isnull=True).values_list("pk", flat=True)
        ) + list(MailAccount.objects.filter(next_poll_at__lte=now).values_list("pk", flat=True))


def _prepare(account: MailAccount) -> _Work:
    """In the tenant context."""
    stored_uids: dict[tuple[str, int], set[int]] = {}
    for folder, uidvalidity, uid in MailMessage.objects.filter(account=account).values_list(
        "folder", "uidvalidity", "uid"
    ):
        stored_uids.setdefault((folder, uidvalidity), set()).add(uid)
    return _Work(
        sealed=bytes(account.sealed_credential),
        folders=list(account.folders),
        senders=sender_list.for_person(),
        cursor=dict(account.cursor or {}),
        stored_uids=stored_uids,
        stored_keys=set(MailMessage.objects.values_list("message_key", flat=True)),
        suggest=account.suggest_senders,
        address=account.address,
    )


def _store(
    account_id: int,
    where: tuple[str, int, int],
    parsed: Parsed,
    sender: Sender,
    size: int,
    raw: bytes | None,
) -> bool:
    """In the tenant context. False when the message was already stored."""
    folder, uidvalidity, uid = where
    try:
        with transaction.atomic():
            message = MailMessage.objects.create(
                account_id=account_id,
                folder=folder,
                uidvalidity=uidvalidity,
                uid=uid,
                message_key=parsed.key,
                from_address=parsed.from_address,
                from_name=parsed.from_name,
                subject=parsed.subject,
                sent_at=parsed.sent_at,
                admitted_by=sender.value,
                admitted_because=sender.reason,
                authentication=parsed.authentication.as_json(),
                text=parsed.text if raw is not None else "",
                truncated=parsed.truncated,
                size=size,
                outcome=FetchOutcome.STORED if raw is not None else FetchOutcome.TOO_LARGE,
            )
            if raw is not None:
                MailMessageBlob.objects.create(message=message, raw=raw)
    except IntegrityError:
        return False
    return True


def _take(
    user_id: int,
    account_id: int,
    work: _Work,
    where: tuple[str, int, int],
    envelope: Envelope,
    fetch_body: Any,
) -> str:
    """Decide on one message and store it. Returns what became of it (a key of the counts)."""
    address, message_id = parse_headers(envelope.headers)
    sender = sender_list.admitting(work.senders, address)
    if sender is None:
        return "passed_over"
    if message_id and message_id in work.stored_keys:
        return "already_had"
    if envelope.size > settings.DOCUMENT_MAX_BYTES:
        parsed, raw = parse(envelope.headers), None
    else:
        raw = fetch_body(envelope.uid)
        parsed = parse(raw)
    with tenant_context(user_id):
        stored = _store(account_id, where, parsed, sender, envelope.size or len(raw or b""), raw)
    work.stored_keys.add(parsed.key)
    if not stored:
        return "already_had"
    return "stored" if raw is not None else "too_large"


def poll(user_id: int, account_id: int, *, today: date | None = None) -> dict[str, int]:
    """In the mail reader. One run over one mailbox; returns what it did."""
    now = timezone.now()
    today = today or now.date()
    with tenant_context(user_id):
        account = MailAccount.objects.filter(pk=account_id).first()
        if account is None:
            return {}
        work = _prepare(account)
    since = today - timedelta(days=LOOKBACK_DAYS)
    deadline = time.monotonic() + RUN_SECONDS
    bodies, more, error = 0, False, ""
    cursor = dict(work.cursor)
    try:
        with opened(work.sealed) as mailbox:
            for folder in work.folders:
                info = mailbox.open(folder)
                state = cursor.get(folder) or {}
                same = state.get("uidvalidity") == info.uidvalidity
                passed = set(state.get("passed", [])) if same else set()
                stored = work.stored_uids.get((folder, info.uidvalidity), set())
                found = mailbox.search(since=since, senders=[s.value for s in work.senders])
                fresh = [uid for uid in found if uid not in stored and uid not in passed]
                for envelope in mailbox.envelopes(fresh, ENVELOPE_FIELDS) if fresh else []:
                    if bodies >= BODIES_PER_RUN or time.monotonic() > deadline:
                        more = True
                        break
                    where = (folder, info.uidvalidity, envelope.uid)
                    outcome = _take(user_id, account_id, work, where, envelope, mailbox.message)
                    work.counts[outcome] += 1
                    if outcome in {"stored", "too_large"}:
                        bodies += 1
                    else:
                        passed.add(envelope.uid)
                scanned = int(state.get("suggested_through", 0)) if same else 0
                if work.suggest and not more:
                    found_here, scanned = suggesting.scan(
                        mailbox,
                        since=since,
                        after_uid=scanned,
                        listed=work.senders,
                        own_address=work.address,
                    )
                    for value, evidence in found_here.items():
                        merged = work.suggested.setdefault(value, suggesting.Evidence())
                        merged.matched += evidence.matched
                        merged.subjects = (merged.subjects + evidence.subjects)[:3]
                cursor[folder] = {
                    "uidvalidity": info.uidvalidity,
                    "passed": sorted(passed)[-PASSED_KEPT:],
                    "suggested_through": scanned,
                }
                if more:
                    break
    except MailError as failure:
        error = failure.code
    with tenant_context(user_id):
        account = MailAccount.objects.filter(pk=account_id).first()
        if account is not None:
            record_attempt(account, error, now)
            if not error:
                account.cursor = cursor
                account.next_poll_at = None
                work.counts["suggested"] = suggesting.remember(work.suggested, now)
                if not more and account.backfill_done_at is None:
                    # The end of the run, not its start: a message fetched in this last run
                    # belongs to the look back, which is announced once, not message by message.
                    account.backfill_done_at = timezone.now()
                account.save(update_fields=["cursor", "next_poll_at", "backfill_done_at"])
    work.counts["failed"] = int(bool(error))
    work.counts["more"] = int(more)
    return work.counts
