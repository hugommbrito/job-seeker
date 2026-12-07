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

import pydantic
from django.conf import settings
from django.db import IntegrityError, transaction
from django.http import HttpRequest
from django.shortcuts import get_object_or_404
from ninja import Field, Query, Router, Schema, Status
from ninja.errors import HttpError
from pydantic import StringConstraints

from apps.accounts.demo import demo_denied, demo_readable
from apps.applications.api import WebUrl
from apps.companies.models import MAX_COMPANIES, AtsType, Company
from apps.profiles.models import MAX_TAGS, TAG_PATTERN, Focus, Unfollowed, Watch, WatchOrigin
from apps.ranking.judging import rescore_judged
from apps.ranking.models import PostingScore
from apps.ranking.pipeline import load_person
from apps.sources.detect import board_from_url, board_page, is_refused_site
from apps.sources.linking import name_key
from apps.sources.models import RunKind, RunOutcome, SourceRun
from apps.tenancy.context import current_user_id

companies_router = Router(tags=["discovery"])
watchlist_router = Router(tags=["discovery"])

Note = Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)]
# A sector, in a word or two: "fintech", "health", "developer tools".
OwnTag = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, to_lower=True, min_length=1, max_length=30, pattern=TAG_PATTERN
    ),
]
CompanyName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class CompanyOut(Schema):
    id: int
    name: str
    site: str
    # Its board's public page, where a person can learn about it. Empty without a board.
    board_url: str
    tags: list[str]
    ats_type: AtsType
    # Whether the signed-in person follows it.
    watched: bool


class WatchOut(Schema):
    id: int
    company: CompanyOut
    note: str
    origin: WatchOrigin
    focus: Focus
    # The person's own tags, and what the model proposed for them to accept or change.
    tags: list[str]
    suggested_tags: list[str]
    suggested_quote: str
    open_postings: int
    # The last reading of its board: when, and how it ended. Empty before the first.
    last_read_at: datetime | None
    last_read_outcome: RunOutcome | None
    created_at: datetime


class WatchIn(Schema):
    company_id: int
    note: Note = ""


class WatchPatch(Schema):
    # Each is changed only when given.
    note: Note | None = None
    focus: Focus | None = None
    # Saving tags settles a suggestion, whether it was taken, changed or put aside.
    tags: Annotated[list[OwnTag], Field(max_length=MAX_TAGS)] | None = None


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
        board_url=board_page(company.ats_type, company.ats_slug),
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
        origin=WatchOrigin(watch.origin),
        focus=Focus(watch.focus),
        tags=watch.tags,
        suggested_tags=watch.suggested_tags,
        suggested_quote=watch.suggested_quote,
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
    """Change the note, the focus or the tags. A judged posting of the company has its score
    made again at once: focus and tags count in it, and neither needs the model."""
    watch = get_object_or_404(Watch.objects.select_related("company"), pk=watch_id)
    if payload.note is not None:
        watch.note = payload.note
    rescore = False
    if payload.focus is not None and payload.focus != watch.focus:
        watch.focus, rescore = payload.focus, True
    if payload.tags is not None:
        tags = list(dict.fromkeys(payload.tags))
        rescore = rescore or tags != watch.tags
        watch.tags, watch.suggested_tags, watch.suggested_quote = tags, [], ""
    watch.save()
    if rescore:
        _rescore_company(watch.company_id)
    return _watch_out(watch)


def _rescore_company(company_id: int) -> None:
    try:
        person = load_person(current_user_id())
    except pydantic.ValidationError:
        # Weights the scorer does not know: nothing is scored until the person fixes them.
        return
    rescore_judged(
        person,
        PostingScore.objects.filter(posting__company_id=company_id),
        settings.DEFAULT_CURRENCY,
    )


@watchlist_router.delete("/{int:watch_id}", response={204: None})
@demo_denied
def unfollow(request: HttpRequest, watch_id: int) -> Status[None]:
    """Stop following. The company and its postings stay in the shared catalog, and a saved
    search that finds the company again does not follow it again: the person said no."""
    watch = get_object_or_404(Watch.objects.select_related("company"), pk=watch_id)
    with transaction.atomic():
        Unfollowed.objects.get_or_create(
            company_id=watch.company_id, defaults={"name_key": name_key(watch.company.name)}
        )
        watch.delete()
    return Status(204, None)
