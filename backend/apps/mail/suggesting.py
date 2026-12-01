"""The opt-in pass over headers: senders that seem to be about jobs, for the person to approve.

Plan, Phase 4: an opt-in, rules-only pass over headers surfaces "possibly related" senders; it
involves no model. Only the From and Subject lines of the folder's messages are fetched, never a
body. A header that matches no rule is dropped where it was read; for a sender that matches,
the app keeps the sender, how many messages matched, and up to three subjects, so the person can
see why it was suggested. Nothing is read from a suggested sender until the person approves it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from apps.mail.models import MailSender, SenderStatus
from apps.mail.parsing import parse
from apps.mail.reader import Mailbox
from apps.mail.senders import FREE_MAIL, Sender, admitting, domain_of

# The newest messages looked at in one pass over a folder.
MAX_SCANNED = 2000
SUBJECTS_KEPT = 3

# Words of a subject line about an application, in English and French.
_SUBJECT = re.compile(
    r"\b(?:applications?|applying|applied|candidate|candidacy|candidature|interviews?|"
    r"entrevue|entretien|recruit(?:er|ing|ment)|recrutement|hiring|job offer|offer letter|"
    r"offre d'emploi|assessment|next steps|your profile|position|poste)\b",
    re.IGNORECASE,
)
# Words of a sender's address or name that say it writes about jobs.
_SENDER_WORDS = frozenset(
    {
        "career",
        "careers",
        "job",
        "jobs",
        "recruiting",
        "recruiter",
        "recruitment",
        "talent",
        "hiring",
        "hr",
        "rh",
        "emploi",
        "emplois",
        "carrieres",
    }
)
_WORD = re.compile(r"[a-z]+")


@dataclass
class Evidence:
    matched: int = 0
    subjects: list[str] = field(default_factory=list)


def related(address: str, name: str, subject: str) -> bool:
    """The rules: a subject about an application, or a sender named for jobs."""
    if _SUBJECT.search(subject):
        return True
    words = set(_WORD.findall(address.partition("@")[0].lower()))
    words |= set(_WORD.findall(name.lower()))
    return bool(words & _SENDER_WORDS)


def value_for(address: str) -> str:
    """What to suggest: the domain, or the one address when the domain is anyone's."""
    domain = domain_of(address)
    if not domain:
        return ""
    return address.lower() if domain in FREE_MAIL else domain


def scan(
    mailbox: Mailbox,
    *,
    since: date,
    after_uid: int,
    listed: list[Sender],
    own_address: str,
) -> tuple[dict[str, Evidence], int]:
    """In the mail reader, on an open folder. Returns what matched, and the highest UID seen."""
    uids = [uid for uid in mailbox.search_since(since) if uid > after_uid][-MAX_SCANNED:]
    if not uids:
        return {}, after_uid
    own_domain = domain_of(own_address)
    found: dict[str, Evidence] = {}
    for envelope in mailbox.envelopes(uids, ["FROM", "SUBJECT"]):
        header = parse(envelope.headers)
        address = header.from_address
        if not address or address == own_address.lower() or domain_of(address) == own_domain:
            continue
        if admitting(listed, address) is not None:
            continue
        if not related(address, header.from_name, header.subject):
            continue
        value = value_for(address)
        if not value:
            continue
        evidence = found.setdefault(value, Evidence())
        evidence.matched += 1
        if header.subject and len(evidence.subjects) < SUBJECTS_KEPT:
            evidence.subjects.append(header.subject[:200])
    return found, max(uids)


def remember(found: dict[str, Evidence], now: datetime) -> int:
    """In the tenant context. New suggestions are stored; a sender already decided is left as
    the person decided it. Returns how many senders are newly suggested."""
    created = 0
    decided: dict[str, Any] = {sender.value: sender for sender in MailSender.objects.all()}
    for value, evidence in found.items():
        known = decided.get(value)
        if known is None:
            MailSender.objects.create(
                value=value,
                status=SenderStatus.SUGGESTED,
                matched=evidence.matched,
                subjects=evidence.subjects,
                last_seen_at=now,
            )
            created += 1
        elif known.status == SenderStatus.SUGGESTED:
            known.matched += evidence.matched
            known.subjects = (list(known.subjects) + evidence.subjects)[:SUBJECTS_KEPT]
            known.last_seen_at = now
            known.save(update_fields=["matched", "subjects", "last_seen_at", "updated_at"])
    return created
