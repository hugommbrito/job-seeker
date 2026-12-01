"""Whose mail is read: the server-side filter that keeps the rest of a mailbox unread.

Plan, Phase 4: the sender list is the application-tracking and scheduling domains shipped here,
plus the company domains of the person's applications and watchlist, subdomains included. The
mail server is asked only for messages from these senders; everything else in the mailbox is
never fetched, never stored and never shown to a model.

IMAP matches FROM as a substring, so the server's answer is checked again here, exactly, against
the address in each message's From header (``admitting``).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlsplit

from apps.applications.models import Application, Contact
from apps.companies.models import Company
from apps.mail.models import MailSender, SenderStatus
from apps.profiles.models import Watch
from apps.ranking.models import PostingScore
from apps.sources.linking import name_key

# Systems that send an applicant's mail on an employer's behalf. Each sends for many employers,
# so a message from one says nothing about which application it is: the reading of its text
# does (``apps.mail.linking``).
SHIPPED: tuple[tuple[str, str], ...] = (
    # Applicant-tracking systems.
    ("greenhouse.io", "ats"),
    ("greenhouse-mail.io", "ats"),
    ("lever.co", "ats"),
    ("ashbyhq.com", "ats"),
    ("myworkday.com", "ats"),
    ("myworkdayjobs.com", "ats"),
    ("smartrecruiters.com", "ats"),
    ("icims.com", "ats"),
    ("jobvite.com", "ats"),
    ("taleo.net", "ats"),
    ("successfactors.com", "ats"),
    ("successfactors.eu", "ats"),
    ("bamboohr.com", "ats"),
    ("workable.com", "ats"),
    ("workablemail.com", "ats"),
    ("recruitee.com", "ats"),
    ("teamtailor.com", "ats"),
    ("breezy.hr", "ats"),
    ("applytojob.com", "ats"),
    ("jazzhr.com", "ats"),
    ("pinpointhq.com", "ats"),
    ("avature.net", "ats"),
    ("dayforcehcm.com", "ats"),
    ("paradox.ai", "ats"),
    # Interview scheduling.
    ("calendly.com", "scheduling"),
    ("goodtime.io", "scheduling"),
    ("modernloop.io", "scheduling"),
    ("prelude.co", "scheduling"),
    # Take-home tests and recorded interviews.
    ("codesignal.com", "assessment"),
    ("hackerrank.com", "assessment"),
    ("hackerrankforwork.com", "assessment"),
    ("coderpad.io", "assessment"),
    ("codility.com", "assessment"),
    ("testgorilla.com", "assessment"),
    ("hirevue.com", "assessment"),
    # The one address of each job board that confirms an application sent through it. The
    # board's other mail (alerts, news) is not read.
    ("jobs-noreply@linkedin.com", "job_board"),
    ("indeedapply@indeed.com", "job_board"),
)

# Where anyone can have an address. A recruiter writing from one of these lets in that address,
# never the whole domain.
FREE_MAIL = frozenset(
    {
        "gmail.com",
        "googlemail.com",
        "outlook.com",
        "hotmail.com",
        "live.com",
        "msn.com",
        "yahoo.com",
        "yahoo.ca",
        "icloud.com",
        "me.com",
        "mac.com",
        "aol.com",
        "proton.me",
        "protonmail.com",
        "pm.me",
        "zoho.com",
        "zohomail.com",
        "gmx.com",
        "mail.com",
        "fastmail.com",
        "hey.com",
        "yandex.com",
        "rogers.com",
        "bell.net",
        "shaw.ca",
        "sympatico.ca",
    }
)

_DOMAIN = re.compile(r"^(?=.{4,253}$)[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9-]{1,63})+$")
_ADDRESS = re.compile(r"^[a-z0-9._%+-]{1,64}@[a-z0-9.-]{4,253}$")


@dataclass(frozen=True)
class Sender:
    # A domain (its subdomains included) or one exact address, in lower case.
    value: str
    # Why it is on the list: ats, scheduling, assessment, job_board, application, watchlist,
    # approved.
    reason: str

    @property
    def is_address(self) -> bool:
        return "@" in self.value

    def admits(self, address: str) -> bool:
        address = address.strip().lower()
        if self.is_address:
            return address == self.value
        domain = address.rpartition("@")[2]
        return domain == self.value or domain.endswith("." + self.value)


def domain_of(value: str) -> str:
    """A plain domain from an address, a URL or a domain; "" when there is none."""
    value = value.strip().lower()
    if "@" in value:
        value = value.rpartition("@")[2]
    elif "/" in value or ":" in value:
        value = urlsplit(value if "//" in value else f"//{value}").hostname or ""
    value = value.removeprefix("www.").rstrip(".")
    return value if _DOMAIN.match(value) else ""


def admitting(senders: list[Sender], address: str) -> Sender | None:
    """The first entry that lets this sender in, or None."""
    return next((sender for sender in senders if sender.admits(address)), None)


class _List:
    def __init__(self) -> None:
        self.senders: dict[str, Sender] = {}

    def domain(self, value: str, reason: str) -> None:
        domain = domain_of(value)
        if domain and domain not in FREE_MAIL:
            self.senders.setdefault(domain, Sender(domain, reason))

    def address(self, value: str, reason: str) -> None:
        address = value.strip().lower()
        if not _ADDRESS.match(address):
            return
        if address.rpartition("@")[2] in FREE_MAIL:
            self.senders.setdefault(address, Sender(address, reason))
        else:
            self.domain(address, reason)

    def company(self, company: Company | None, reason: str) -> None:
        if company is None:
            return
        for value in company.email_domains or []:
            if isinstance(value, str):
                self.domain(value, reason)
        if company.site:
            self.domain(company.site, reason)


def application_senders() -> dict[int, list[Sender]]:
    """In the person's tenant context: for each application, the senders that are its company.

    The catalog's company of the same name (when exactly one has it), the company of a posting
    saved from the feed, and the address of anyone recorded as a contact on it.
    """
    catalog: dict[str, list[Company]] = {}
    for company in Company.objects.all():
        catalog.setdefault(name_key(company.name), []).append(company)
    lists: dict[int, _List] = {}
    for application_id, name in Application.objects.values_list("pk", "company_name"):
        same = catalog.get(name_key(name), [])
        if len(same) == 1:
            lists.setdefault(application_id, _List()).company(same[0], "application")
    for score in PostingScore.objects.filter(application__isnull=False).select_related(
        "posting__company"
    ):
        assert score.application_id is not None
        lists.setdefault(score.application_id, _List()).company(
            score.posting.company, "application"
        )
    for application_id, email in Contact.objects.exclude(email="").values_list(
        "application_id", "email"
    ):
        lists.setdefault(application_id, _List()).address(email, "application")
    return {key: list(found.senders.values()) for key, found in lists.items()}


def for_person() -> list[Sender]:
    """In the person's tenant context: every sender whose mail is read for them."""
    found = _List()
    for value, reason in SHIPPED:
        if "@" in value:
            found.senders.setdefault(value, Sender(value, reason))
        else:
            found.domain(value, reason)
    for senders in application_senders().values():
        for sender in senders:
            found.senders.setdefault(sender.value, sender)
    for watch in Watch.objects.select_related("company"):
        found.company(watch.company, "watchlist")
    # Senders the person approved, from the header pass or typed in.
    for value in MailSender.objects.filter(status=SenderStatus.APPROVED).values_list(
        "value", flat=True
    ):
        found.senders.setdefault(value, Sender(value, "approved"))
    return list(found.senders.values())
