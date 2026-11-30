"""Following companies: the per-user watchlist over the shared catalog of companies.

A person sees a company's postings only by following it. The catalog of companies itself is
shared: a member can search it by name, and can add a company to it by giving the address of
its board on one of the three systems the app reads. The guest sees neither: the demo has no
watchlist, so that it never shows the live catalog.

Adding a company makes no request anywhere. The board is recognised from the address alone,
and whether it really exists is found out by the worker's next reading.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from django.db import IntegrityError, transaction
from django.http import HttpRequest
from django.shortcuts import get_object_or_404
from ninja import Query, Router, Schema, Status
from ninja.errors import HttpError
from pydantic import StringConstraints

from apps.accounts.demo import demo_denied, demo_readable
from apps.applications.api import WebUrl
from apps.companies.models import AtsType, Company
from apps.profiles.models import Watch
from apps.sources.detect import board_from_url, is_refused_site
from apps.sources.models import RunKind, RunOutcome, SourceRun

companies_router = Router(tags=["discovery"])
watchlist_router = Router(tags=["discovery"])

# A ceiling on what members can add to the shared catalog: each company is a board to read.
MAX_COMPANIES = 300

Note = Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)]
CompanyName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class CompanyOut(Schema):
    id: int
    name: str
    site: str
    tags: list[str]
    ats_type: AtsType
    # Whether the signed-in person follows it.
    watched: bool


class WatchOut(Schema):
    id: int
    company: CompanyOut
    note: str
    open_postings: int
    # The last reading of its board: when, and how it ended. Empty before the first.
    last_read_at: datetime | None
    last_read_outcome: RunOutcome | None
    created_at: datetime


class WatchIn(Schema):
    company_id: int
    note: Note = ""


class WatchPatch(Schema):
    note: Note


class CompanyByUrlIn(Schema):
    # The address of the company's board, or of any posting on it.
    url: WebUrl
    name: CompanyName | None = None
    note: Note = ""


def _company_out(company: Company, watched: bool) -> CompanyOut:
    return CompanyOut(
        id=company.pk,
        name=company.name,
        site=company.site,
        tags=company.tags,
        ats_type=AtsType(company.ats_type),
        watched=watched,
    )


def _watch_out(watch: Watch) -> WatchOut:
    company = watch.company
    last = (
        SourceRun.objects.filter(company=company, kind=RunKind.POLL).order_by("-started_at").first()
    )
    return WatchOut(
        id=watch.pk,
        company=_company_out(company, True),
        note=watch.note,
        # The board's own. A search result with this employer's name is attached to the company
        # too, and counting it here would show the same job twice beside "read at".
        open_postings=company.postings.filter(
            closed_at__isnull=True, source=company.ats_type
        ).count(),
        last_read_at=last.started_at if last else None,
        last_read_outcome=RunOutcome(last.outcome) if last else None,
        created_at=watch.created_at,
    )


@companies_router.get("", response=list[CompanyOut])
@demo_denied
def search_companies(
    request: HttpRequest,
    q: Annotated[str, Query(max_length=100)] = "",
) -> list[CompanyOut]:
    """Companies in the shared catalog whose name contains ``q``, to choose one to follow."""
    companies = Company.objects.filter(active=True)
    if q.strip():
        companies = companies.filter(name__icontains=q.strip())
    watched = set(Watch.objects.values_list("company_id", flat=True))
    return [
        _company_out(company, company.pk in watched) for company in companies.order_by("name")[:50]
    ]


@companies_router.post("", response={201: WatchOut})
@demo_denied
def add_company(request: HttpRequest, payload: CompanyByUrlIn) -> Status[WatchOut]:
    """Follow the company whose board is at this address, adding it to the catalog if new."""
    if is_refused_site(payload.url):
        raise HttpError(
            422, "That site cannot be read. Give the address of the company's own job board."
        )
    board = board_from_url(payload.url)
    if board is None:
        raise HttpError(
            422,
            "That address is not a job board this app can read. It reads boards on "
            "Greenhouse, Lever and Ashby: open one of the company's postings and paste its "
            "address.",
        )
    company = Company.objects.filter(ats_type=board.ats_type, ats_slug__iexact=board.slug).first()
    if company is None:
        if Company.objects.count() >= MAX_COMPANIES:
            raise HttpError(409, "The catalog is full. Ask the owner to make room.")
        company = Company.objects.create(
            # Without a name, the board's own until someone corrects it in the admin.
            name=payload.name or board.slug,
            ats_type=board.ats_type,
            ats_slug=board.slug,
        )
    watch, _ = Watch.objects.get_or_create(company=company, defaults={"note": payload.note})
    return Status(201, _watch_out(watch))


@watchlist_router.get("", response=list[WatchOut])
@demo_readable
def list_watches(request: HttpRequest) -> list[WatchOut]:
    watches = Watch.objects.select_related("company").order_by("company__name")
    return [_watch_out(watch) for watch in watches]


@watchlist_router.post("", response={201: WatchOut})
@demo_denied
def follow(request: HttpRequest, payload: WatchIn) -> Status[WatchOut]:
    company = Company.objects.filter(pk=payload.company_id, active=True).first()
    if company is None:
        raise HttpError(422, "That company is not in the catalog.")
    try:
        with transaction.atomic():
            watch = Watch.objects.create(company=company, note=payload.note)
    except IntegrityError as error:
        raise HttpError(409, "You already follow this company.") from error
    return Status(201, _watch_out(watch))


@watchlist_router.patch("/{int:watch_id}", response=WatchOut)
@demo_denied
def annotate(request: HttpRequest, watch_id: int, payload: WatchPatch) -> WatchOut:
    watch = get_object_or_404(Watch.objects.select_related("company"), pk=watch_id)
    watch.note = payload.note
    watch.save(update_fields=["note"])
    return _watch_out(watch)


@watchlist_router.delete("/{int:watch_id}", response={204: None})
@demo_denied
def unfollow(request: HttpRequest, watch_id: int) -> Status[None]:
    """Stop following. The company and its postings stay in the shared catalog."""
    get_object_or_404(Watch, pk=watch_id).delete()
    return Status(204, None)
