"""Which application a message is about.

Plan, Phase 4: by sender domain, company and title similarity (pg_trgm). One application that
stands out is linked; several that fit about as well are left for the person to pick from; none
means a new card is proposed. The model's reading supplies the company and the role, each backed
by the message's own words (``apps.mail.reading``); the sender is the message's own header.

A message from an applicant-tracking system says nothing by its sender about the employer: the
system sends for all of them. Its company and role decide, which is how two messages from the
same system with the same subject, which differ only by the role in their text, reach two
different applications.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from django.contrib.postgres.search import TrigramSimilarity
from django.db.models import FloatField, Value
from django.db.models.functions import Lower

from apps.applications.models import Application
from apps.mail.models import LinkState, MailMessage, MailReading, ReadingStatus
from apps.mail.senders import Sender
from apps.sources.linking import name_key, title_key

# Trigram similarity at which another spelling of a company's name still counts as that
# company ("Example Corp" and "Example Corporation Canada"). Below it, it is another company.
SAME_COMPANY = 0.45
# Trigram similarity at which a title counts as naming the same role.
SAME_ROLE = 0.5
# How far ahead the best application has to be for the link to be made without asking.
MARGIN = 0.1
# A closed application is a less likely subject than an open one, other things equal.
CLOSED = 0.05
# At most this many are offered to pick from.
SHOWN = 5


@dataclass(frozen=True)
class Candidate:
    application_id: int
    score: float
    why: list[str] = field(default_factory=list)

    def as_json(self) -> dict[str, object]:
        return {"application_id": self.application_id, "score": self.score, "why": self.why}


def _found(reading: MailReading | None) -> tuple[str, str]:
    if reading is None or reading.status != ReadingStatus.READ:
        return "", ""
    return reading.company, reading.role


def candidates(
    message: MailMessage,
    reading: MailReading | None,
    by_application: dict[int, list[Sender]],
) -> list[Candidate]:
    """In the person's tenant context: the applications this message may be about, best first."""
    company, role = _found(reading)
    applications = Application.objects.annotate(
        company_similarity=(
            TrigramSimilarity(Lower("company_name"), company.lower())
            if company
            else Value(0.0, output_field=FloatField())
        ),
        role_similarity=(
            TrigramSimilarity(Lower("role_title"), role.lower())
            if role
            else Value(0.0, output_field=FloatField())
        ),
    )
    found = []
    for application in applications:
        why = []
        senders = by_application.get(application.pk, [])
        if any(sender.admits(message.from_address) for sender in senders):
            company_score, reason = 1.0, "sender"
        elif company and name_key(company) == name_key(application.company_name):
            company_score, reason = 1.0, "company"
        else:
            company_score, reason = float(application.company_similarity), "company_similar"
        if company_score < SAME_COMPANY:
            continue
        why.append(reason)
        if role:
            if title_key(role) == title_key(application.role_title):
                role_score = 1.0
            else:
                role_score = float(application.role_similarity)
            if role_score >= SAME_ROLE:
                why.append("role")
            score = (company_score + role_score) / 2
        else:
            score = company_score
        if not application.is_open:
            score -= CLOSED
        found.append(Candidate(application.pk, round(score, 3), why))
    found.sort(key=lambda candidate: (-candidate.score, -candidate.application_id))
    return found[:SHOWN]


def decide(found: list[Candidate]) -> tuple[str, int | None]:
    """The link state, and the application when one stands out."""
    if not found:
        return LinkState.NONE, None
    if len(found) == 1 or found[0].score - found[1].score >= MARGIN:
        return LinkState.MATCHED, found[0].application_id
    return LinkState.AMBIGUOUS, None
