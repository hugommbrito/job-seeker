"""Finding the boards of the employers a saved search names, and following them for the person.

An aggregator's posting is only the first lines of a job, so it is never judged (ADR 0017). The
same job is usually on the employer's own board, where it is read whole and judged. This looks
for that board on the three systems the app reads, under the names the employer's own name
suggests, and takes one only when a job the search found is on it under the same title: a board
of a similar name is most often somebody else's. Every request is one of the source's public,
documented reads, paced and paused like any other (project rule 7); a board that is not there is
an answer, not a failure of the source.

Then each person whose searches named a company with a board follows it, marked as followed for
them, unless they already follow it, hid it, or once stopped following it (ADR 0047).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from functools import partial

from django.db import transaction
from django.utils import timezone

from apps.accounts.models import Role, User
from apps.companies.models import MAX_COMPANIES, AtsType, Company
from apps.postings.models import JobPosting
from apps.profiles.models import SearchMatch, Unfollowed, Watch, WatchOrigin
from apps.ranking.models import HiddenCompany
from apps.sources.connectors import BOARD_SOURCES
from apps.sources.connectors.base import BoardReading, BoardSource
from apps.sources.detect import SLUG
from apps.sources.http import PoliteClient, SourceHttpError
from apps.sources.linking import name_key, title_key
from apps.sources.models import EmployerProbe, ProbeOutcome, RunKind, RunOutcome, Source
from apps.sources.polling import recorded_read
from apps.tenancy.context import tenant_context

# Employers looked for in one run, each at most six requests (two names on three systems). The
# task runs every hour, so a day's new employers are looked for within the day.
PROBES_PER_RUN = 3
# An employer with no board found is looked for again after this: boards move.
PROBE_AGAIN_AFTER = timedelta(days=30)


@dataclass
class Employer:
    key: str
    # As the aggregator writes it.
    name: str
    # The titles the searches found under it, compared as linking compares them.
    titles: set[str] = field(default_factory=set)
    results: int = 0


@dataclass(frozen=True)
class Board:
    source: str
    slug: str


class NoBoard(BoardReading):
    """Nothing under that name: a 404, which says nothing about the source's health."""


def slugs_for(name: str) -> list[str]:
    """The names a board for this employer is most likely to have, in the order to try them."""
    words = name_key(name).split()
    candidates = ["".join(words), "-".join(words)]
    return [slug for slug in dict.fromkeys(candidates) if slug and SLUG.match(slug)]


def _people() -> list[int]:
    # The guest has no searches; its rows are made up.
    return list(User.objects.exclude(role=Role.DEMO).values_list("pk", flat=True))


def employers_seen() -> list[Employer]:
    """The employers people's saved searches named that are in no catalog company, the ones with
    the most results first. Which person searched is not kept: only the employer's name."""
    found: dict[str, Employer] = {}
    for user_id in _people():
        with tenant_context(user_id):
            rows = list(
                JobPosting.objects.filter(
                    source=Source.ADZUNA,
                    company__isnull=True,
                    closed_at__isnull=True,
                    pk__in=SearchMatch.objects.values("posting_id"),
                ).values_list("company_name", "title")
            )
        for name, title in rows:
            key = name_key(name)
            if not key:
                continue
            employer = found.setdefault(key, Employer(key=key, name=name.strip()[:200]))
            employer.titles.add(title_key(title))
            employer.results += 1
    return sorted(found.values(), key=lambda employer: (-employer.results, employer.key))


def _read(source: BoardSource, slug: str, http: PoliteClient) -> BoardReading:
    try:
        return source.read_board(slug, http)
    except SourceHttpError as failure:
        if failure.reason == "http_404":
            return NoBoard()
        raise


def probe(employer: Employer, http: PoliteClient) -> tuple[ProbeOutcome | None, Board | None]:
    """Look for the employer's board. None for the outcome when a source was paused or busy:
    the answer is not known yet, and the employer is looked for again at the next run."""
    unconfirmed = False
    for slug in slugs_for(employer.name):
        for source in BOARD_SOURCES.values():
            run, reading = recorded_read(
                source, partial(_read, source, slug, http), board=slug, kind=RunKind.PROBE
            )
            if reading is None:
                if run.outcome == RunOutcome.PAUSED:
                    return None, None
                # An answer the app could not read under that name: no board it can use there.
                continue
            if isinstance(reading, NoBoard):
                run.error = "no_board"
                run.save(update_fields=["error"])
                continue
            if any(title_key(posting.title) in employer.titles for posting in reading.postings):
                return ProbeOutcome.FOUND, Board(source.name, slug)
            unconfirmed = True
    return (ProbeOutcome.UNCONFIRMED if unconfirmed else ProbeOutcome.NONE), None


def adopt(employer: Employer, board: Board) -> Company | None:
    """The catalog's company for this board, added when the catalog has none and has room,
    with the employer's results so far attached to it. None when the catalog is full."""
    with transaction.atomic():
        company = Company.objects.filter(ats_type=board.source, ats_slug__iexact=board.slug).first()
        if company is None:
            if Company.objects.count() >= MAX_COMPANIES:
                return None
            # Under the aggregator's name, so that later results find it by name. Its board is
            # due at once (no next poll), and its first reading links the repeats.
            company = Company.objects.create(
                name=employer.name, ats_type=board.source, ats_slug=board.slug
            )
        first_word = employer.key.split()[0]
        for posting in JobPosting.objects.filter(
            source=Source.ADZUNA, company__isnull=True, company_name__icontains=first_word
        ):
            if name_key(posting.company_name) == employer.key:
                posting.company = company
                posting.save(update_fields=["company"])
    return company


def follow_found() -> int:
    """Follow, for each person, the companies with a board that their searches named. Never
    one they follow already, hid, or once stopped following. Returns how many were followed."""
    followed = 0
    for user_id in _people():
        with tenant_context(user_id):
            named = set(
                JobPosting.objects.filter(
                    source=Source.ADZUNA,
                    closed_at__isnull=True,
                    company__isnull=False,
                    company__active=True,
                    pk__in=SearchMatch.objects.values("posting_id"),
                )
                .exclude(company__ats_type=AtsType.NONE)
                .values_list("company_id", flat=True)
            )
            named -= set(Watch.objects.values_list("company_id", flat=True))
            if not named:
                continue
            # Said no to: by the company, or by its name on whatever board it turns up.
            refused_ids, refused_keys = set(), set()
            for rows in (
                HiddenCompany.objects.values_list("company_id", "name_key"),
                Unfollowed.objects.values_list("company_id", "name_key"),
            ):
                for company_id, key in rows:
                    refused_keys.add(key)
                    if company_id is not None:
                        refused_ids.add(company_id)
            for company in Company.objects.filter(pk__in=named).order_by("id"):
                if company.pk in refused_ids or name_key(company.name) in refused_keys:
                    continue
                Watch.objects.create(company=company, origin=WatchOrigin.AUTO)
                followed += 1
    return followed


def discover(http: PoliteClient, now: datetime | None = None) -> dict[str, int]:
    """Look for a few employers' boards, then follow what was found. Outside any transaction:
    each look is a network call."""
    now = now or timezone.now()
    counts = {"employers": 0, "probed": 0, "found": 0, "followed": 0}
    settled = set(
        EmployerProbe.objects.filter(probed_at__gt=now - PROBE_AGAIN_AFTER).values_list(
            "name_key", flat=True
        )
    ) | set(
        EmployerProbe.objects.filter(outcome=ProbeOutcome.FOUND).values_list("name_key", flat=True)
    )
    waiting = [employer for employer in employers_seen() if employer.key not in settled]
    counts["employers"] = len(waiting)
    if waiting and Company.objects.count() >= MAX_COMPANIES:
        # Nothing found could be added: looking would only spend the sources' patience.
        counts["catalog_full"] = 1
        waiting = []
    for employer in waiting[:PROBES_PER_RUN]:
        outcome, board = probe(employer, http)
        if outcome is None:
            counts["paused"] = 1
            break
        company = adopt(employer, board) if board is not None else None
        if board is not None and company is None:
            counts["catalog_full"] = 1
            break
        EmployerProbe.objects.update_or_create(
            name_key=employer.key,
            defaults={
                "name": employer.name,
                "outcome": outcome,
                "company": company,
                "probed_at": timezone.now(),
            },
        )
        counts["probed"] += 1
        counts["found"] += company is not None
    counts["followed"] = follow_found()
    return counts
