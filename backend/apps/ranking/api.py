"""The feed: a person's ranked postings, each with everything that explains its place.

A posting is reached only through the person's own score row, which exists only for postings
they can see: nobody reads the shared catalog here, and another person's row is not found.
The guest has no rows, so the guest's feed is empty by construction.

Nothing on this page is a bare number. A ranked posting shows the points each component gave
and the verdict on each requirement with the posting's own words; one that was ruled out shows
which filter did it and on what fact; one not judged yet says why.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal
from typing import Annotated, Any, Literal

import pydantic
from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import F, QuerySet
from django.http import HttpRequest
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja import Field, Query, Router, Schema, Status
from ninja.errors import HttpError
from pydantic import StringConstraints

from apps.accounts.demo import demo_denied, demo_readable
from apps.applications import services as applications
from apps.applications.api import ApplicationOut
from apps.applications.models import Application
from apps.companies.models import CompanyOffice, LookupStatus, OfficeLookup
from apps.geo.offices import NOT_FOUND, names_city, office_search_for, unlocated_office_in
from apps.geo.tasks import look_up_office as look_up_office_task
from apps.geo.web_lookup import lookup_for, on_site, site_domain
from apps.postings.models import JobPosting
from apps.profiles.models import Profile
from apps.profiles.settings import SoftSettings
from apps.ranking.extraction import PROMPT_VERSION as EXTRACTION_VERSION
from apps.ranking.judging import OFFICE_UNKNOWN, back_in_play, in_queue_order, queue
from apps.ranking.models import (
    DismissReason,
    HiddenCompany,
    NeedsReview,
    PostingExtraction,
    PostingScore,
    ScoreStage,
)
from apps.ranking.pipeline import dismissal, load_person, within_reach
from apps.ranking.questions import city_of, is_settled, open_reviews, places_of
from apps.sources.linking import name_key
from apps.tenancy.context import current_user_id

router = Router(tags=["feed"])
hidden_router = Router(tags=["feed"])
reviews_router = Router(tags=["feed"])

View = Literal["ranked", "waiting", "ruled_out"]


class PostingBrief(Schema):
    id: int
    title: str
    company_name: str
    location_text: str
    workplace_type: str
    employment_type: str
    url: str
    # Where it was collected from. The client labels an aggregator's postings as its terms ask.
    source: str
    is_snippet: bool
    salary_min: Decimal | None
    salary_max: Decimal | None
    salary_currency: str
    salary_period: str
    salary_origin: str
    published_at: datetime | None
    first_seen_at: datetime


class RequirementOut(Schema):
    id: str
    # The posting's own words. Untrusted text: rendered as text.
    quote: str
    importance: str
    verdict: str
    bullet_ids: list[int]
    # Why code changed or withheld the model's verdict, such as "evidence_level".
    flags: list[str]


class FeedItem(Schema):
    # The id of the person's own score row: what every action on the item names.
    id: int
    posting: PostingBrief
    stage: ScoreStage
    score: float | None
    # Points each component gave the score; they add up to it. And each component's value.
    breakdown: dict[str, float]
    components: dict[str, float | None]
    similarity: float | None
    track: str | None
    eliminated: bool
    eliminations: list[dict[str, Any]]
    reviews: list[dict[str, str]]
    not_evaluated: str
    requirements: list[RequirementOut]
    seniority: str
    # The kind of work, against the track's: same, adjacent, different or unknown, and the
    # posting's words it rests on. Untrusted text: rendered as text.
    role: str
    role_quote: str
    risks: list[str]
    # Set aside by the person ("not for me"): when, and the reason they gave, empty when none.
    dismissed_at: datetime | None
    dismissed_reason: DismissReason
    application_id: int | None
    judged_at: datetime | None
    # Its place in the line for judging, from 1; none when it is not in the line.
    queue_position: int | None = None


class FeedDetail(FeedItem):
    # The posting's text. Untrusted: rendered as text.
    description_text: str


class FeedOut(Schema):
    ranked: int
    waiting: int
    ruled_out: int
    # How many are in the line for judging, and how many are judged a day: none while the
    # stored settings stop the ranking.
    queued: int
    per_day: int | None
    # Waiting and never to be judged as they are: an aggregator sent only their first lines.
    snippets: int
    items: list[FeedItem]


def _brief(posting: JobPosting) -> PostingBrief:
    return PostingBrief(
        id=posting.pk,
        title=posting.title,
        company_name=posting.company_name or (posting.company.name if posting.company else ""),
        location_text=posting.location_text,
        workplace_type=posting.workplace_type,
        employment_type=posting.employment_type,
        url=posting.url,
        source=posting.source,
        is_snippet=posting.description_is_snippet,
        salary_min=posting.salary_min,
        salary_max=posting.salary_max,
        salary_currency=posting.salary_currency,
        salary_period=posting.salary_period,
        salary_origin=posting.salary_origin,
        published_at=posting.published_at,
        first_seen_at=posting.first_seen_at,
    )


def _requirements(score: PostingScore, extraction: dict[str, Any] | None) -> list[RequirementOut]:
    if extraction is None or score.verdicts is None:
        return []
    verdicts = {entry["requirement_id"]: entry for entry in score.verdicts["requirements"]}
    return [
        RequirementOut(
            id=requirement["id"],
            quote=requirement["quote"],
            importance=requirement["importance"],
            verdict=verdicts.get(requirement["id"], {}).get("verdict", "unknown"),
            bullet_ids=verdicts.get(requirement["id"], {}).get("bullet_ids", []),
            flags=verdicts.get(requirement["id"], {}).get("flags", []),
        )
        for requirement in extraction["requirements"]
    ]


def _item(score: PostingScore, extraction: dict[str, Any] | None) -> dict[str, Any]:
    return {
        "id": score.pk,
        "posting": _brief(score.posting),
        "stage": ScoreStage(score.stage),
        "score": score.score,
        "breakdown": score.breakdown,
        "components": score.components,
        "similarity": score.similarity,
        "track": score.track.name if score.track else None,
        "eliminated": score.eliminated,
        "eliminations": score.eliminations,
        "reviews": score.reviews,
        "not_evaluated": score.not_evaluated,
        "requirements": _requirements(score, extraction),
        "seniority": (score.verdicts or {}).get("seniority", "unknown"),
        "role": (score.verdicts or {}).get("role", "unknown"),
        "role_quote": (score.verdicts or {}).get("role_quote", ""),
        "risks": score.risks,
        "dismissed_at": score.dismissed_at,
        "dismissed_reason": DismissReason(score.dismissed_reason),
        "application_id": score.application_id,
        "judged_at": score.judged_at,
    }


def _scores() -> QuerySet[PostingScore]:
    # Open postings only: one that closed has nothing left to apply to. And only those the
    # person can still see: unfollowing a company takes its postings out of the lists.
    return (
        PostingScore.objects.filter(posting__closed_at__isnull=True)
        .filter(within_reach())
        .select_related("posting", "posting__company", "track")
    )


def _view(view: str) -> QuerySet[PostingScore]:
    scores = _scores()
    if view == "ruled_out":
        return scores.filter(eliminated=True).order_by("-updated_at", "-id")
    scores = scores.filter(eliminated=False, application__isnull=True)
    if view == "waiting":
        # The queue's own order, so that the numbers in line read down the list.
        return in_queue_order(scores.exclude(stage=ScoreStage.JUDGED))
    return scores.filter(stage=ScoreStage.JUDGED).order_by(F("score").desc(nulls_last=True), "-id")


def _extractions(scores: list[PostingScore]) -> dict[int, dict[str, Any]]:
    return dict(
        PostingExtraction.objects.filter(
            posting_id__in=[score.posting_id for score in scores],
            prompt_version=EXTRACTION_VERSION,
        ).values_list("posting_id", "data")
    )


@router.get("", response=FeedOut)
@demo_readable
def feed(
    request: HttpRequest,
    view: View = "ranked",
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> FeedOut:
    scores = list(_view(view)[:limit])
    extractions = _extractions(scores)
    line = list(queue().values_list("pk", flat=True))
    places = {pk: place for place, pk in enumerate(line, start=1)} if view == "waiting" else {}
    return FeedOut(
        ranked=_view("ranked").count(),
        waiting=_view("waiting").count(),
        ruled_out=_view("ruled_out").count(),
        queued=len(line),
        per_day=_per_day(),
        snippets=_view("waiting").filter(posting__description_is_snippet=True).count(),
        items=[
            FeedItem(
                **_item(score, extractions.get(score.posting_id)),
                queue_position=places.get(score.pk),
            )
            for score in scores
        ],
    )


def _per_day() -> int | None:
    """How many postings a day are judged for this person. None while their stored settings
    hold a weight the scorer does not know: nothing is judged until they fix it."""
    profile = Profile.objects.filter(user_id=current_user_id()).first()
    try:
        soft = SoftSettings.model_validate((profile.soft if profile else None) or {})
    except pydantic.ValidationError:
        return None
    return soft.judged_per_day


def _score(score_id: int) -> PostingScore:
    return get_object_or_404(_scores_any(), pk=score_id)


def _scores_any() -> QuerySet[PostingScore]:
    return PostingScore.objects.select_related("posting", "posting__company", "track")


@router.get("/{int:score_id}", response=FeedDetail)
@demo_readable
def feed_item(request: HttpRequest, score_id: int) -> FeedDetail:
    score = _score(score_id)
    extraction = _extractions([score]).get(score.posting_id)
    return FeedDetail(**_item(score, extraction), description_text=score.posting.description_text)


def _snapshot(posting: JobPosting, score: PostingScore) -> dict[str, Any]:
    """The frozen copy the application keeps. It outlives the posting and any reset of the
    catalog, and so does what the ranking said of it on the day it was saved."""

    def number(value: Decimal | None) -> str | None:
        return str(value.quantize(Decimal("0.01"))) if value is not None else None

    return {
        "source": posting.source,
        "url": posting.url,
        "title": posting.title,
        "company": posting.company_name or (posting.company.name if posting.company else ""),
        "location": posting.location_text,
        "workplace_type": posting.workplace_type,
        "employment_type": posting.employment_type,
        "salary": {
            "min": number(posting.salary_min),
            "max": number(posting.salary_max),
            "currency": posting.salary_currency,
            "period": posting.salary_period,
            "origin": posting.salary_origin,
        },
        "application_deadline": (
            posting.application_deadline.isoformat() if posting.application_deadline else None
        ),
        "language": posting.language,
        "ai_screening": posting.ai_screening,
        "description": posting.description_text,
        "captured_at": timezone.localtime(timezone.now()).isoformat(),
        "ranking": {"score": score.score, "breakdown": score.breakdown},
    }


@router.post("/{int:score_id}/save", response={201: ApplicationOut})
@demo_denied
def save_to_board(request: HttpRequest, score_id: int) -> Status[Application]:
    """Put the posting on the board as a saved application, with its own copy of the posting."""
    score = _score(score_id)
    if score.application_id is not None:
        raise HttpError(409, "This posting is already on your board.")
    posting = score.posting
    employer = posting.company_name or (posting.company.name if posting.company else "")
    with transaction.atomic():
        application = applications.create_application(
            applications.NewApplication(
                company_name=employer or "Unknown company",
                role_title=posting.title,
                posting_url=posting.url,
                location=posting.location_text[:200],
                source="feed",
                posting_snapshot=_snapshot(posting, score),
            )
        )
        score.application = application
        score.save(update_fields=["application", "updated_at"])
    return Status(201, application)


# --- Setting a posting aside


class DismissalIn(Schema):
    # Why, when the person says; empty when they do not.
    reason: DismissReason = DismissReason.NONE


@router.put("/{int:score_id}/dismissal", response=FeedItem)
@demo_denied
def dismiss(request: HttpRequest, score_id: int, payload: DismissalIn) -> FeedItem:
    """Set the posting aside: ruled out at once with the reason, until it is put back.

    Asked again of a posting already set aside, it changes the reason and nothing else.
    """
    score = _score(score_id)
    if score.application_id is not None:
        raise HttpError(409, "This posting is on your board: close it there instead.")
    if score.eliminated and score.dismissed_at is None:
        raise HttpError(409, "Your filters have already ruled this posting out.")
    score.dismissed_at = score.dismissed_at or timezone.now()
    score.dismissed_reason = payload.reason
    # Not waiting for the next ranking run, as for a hidden company. The score and verdicts stay
    # until that run, which treats it like any posting ruled out.
    score.eliminated = True
    score.eliminations = [dismissal(payload.reason)]
    score.save(
        update_fields=[
            "dismissed_at",
            "dismissed_reason",
            "eliminated",
            "eliminations",
            "updated_at",
        ]
    )
    return FeedItem(**_item(score, _extractions([score]).get(score.posting_id)))


@router.delete("/{int:score_id}/dismissal", response=FeedItem)
@demo_denied
def put_back(request: HttpRequest, score_id: int) -> FeedItem:
    """The posting comes back at once, filtered like any other, with the score it had."""
    score = _score(score_id)
    if score.dismissed_at is None:
        raise HttpError(409, "This posting was not set aside.")
    score.dismissed_at, score.dismissed_reason = None, DismissReason.NONE
    score.save(update_fields=["dismissed_at", "dismissed_reason", "updated_at"])
    try:
        person = load_person(current_user_id())
    except pydantic.ValidationError:
        # Stored weights the scorer does not know: it waits, ruled out, for the next run that
        # can read them, like everything else.
        return FeedItem(**_item(score, _extractions([score]).get(score.posting_id)))
    back_in_play(person, [score], settings.DEFAULT_CURRENCY)
    return FeedItem(**_item(score, _extractions([score]).get(score.posting_id)))


# --- Hiding a company


class HiddenCompanyOut(Schema):
    id: int
    name: str
    created_at: datetime


@router.post("/{int:score_id}/hide-company", response={201: HiddenCompanyOut})
@demo_denied
def hide_company(request: HttpRequest, score_id: int) -> Status[HiddenCompany]:
    """Stop showing this posting's company. Its open postings are ruled out at once."""
    score = _score(score_id)
    posting = score.posting
    name = posting.company_name or (posting.company.name if posting.company else "")
    if not name:
        raise HttpError(409, "This posting names no company to hide.")
    try:
        with transaction.atomic():
            hidden = HiddenCompany.objects.create(
                company=posting.company, name=name[:200], name_key=name_key(name)[:200]
            )
    except IntegrityError as error:
        raise HttpError(409, "This company is already hidden.") from error
    # Not waiting for the next ranking run: what the person asked to stop seeing is gone now.
    hidden_here = [
        other
        for other in PostingScore.objects.filter(eliminated=False).select_related("posting")
        if name_key(other.posting.company_name) == hidden.name_key
        or (posting.company_id is not None and other.posting.company_id == posting.company_id)
    ]
    for other in hidden_here:
        other.eliminated = True
        other.eliminations = [{"reason": "hidden_company"}]
        other.save(update_fields=["eliminated", "eliminations", "updated_at"])
    return Status(201, hidden)


@hidden_router.get("", response=list[HiddenCompanyOut])
@demo_readable
def hidden_companies(request: HttpRequest) -> list[HiddenCompany]:
    return list(HiddenCompany.objects.order_by("name"))


@hidden_router.delete("/{int:hidden_id}", response={204: None})
@demo_denied
def show_company_again(request: HttpRequest, hidden_id: int) -> Status[None]:
    """Its postings come back at once, filtered like any other, with the score they had."""
    get_object_or_404(HiddenCompany, pk=hidden_id).delete()
    # Hiding was undone, so what it ruled out is looked at again now, as hiding ruled it out
    # at once. Every posting ruled out for a hidden company: one of a company still hidden is
    # ruled out again for the same reason.
    hidden = [
        score
        for score in PostingScore.objects.filter(eliminated=True).select_related(
            "posting", "posting__company"
        )
        if any(entry.get("reason") == "hidden_company" for entry in score.eliminations)
    ]
    try:
        person = load_person(current_user_id())
    except pydantic.ValidationError:
        # Stored weights the scorer does not know: nothing is ranked until the person fixes
        # them in Settings, and these postings wait with everything else.
        return Status(204, None)
    back_in_play(person, hidden, settings.DEFAULT_CURRENCY)
    return Status(204, None)


# --- Things only the person can settle


class PlaceOut(Schema):
    """A place found on the map by the company's name. It may be another business with the
    same name, so it is offered with a link to check it, never taken as the office (ADR 0055)."""

    name: str
    address: str
    latitude: float
    longitude: float
    # The place on OpenStreetMap; empty when the geocoder did not say which it was.
    link: str


class PageOut(Schema):
    url: str
    title: str


class LookupOut(Schema):
    """An office looked up on the company's own site (ADR 0057). The address, the words and the
    titles come from the web: the page shows them as text, and links only to the company's site.
    """

    status: str
    # The site that was searched.
    domain: str
    # When found: the address, the page whose words show it, and those words.
    address: str
    page: str
    quote: str
    # Pages of the site the search found, for the person to read when nothing was checked.
    pages: list[PageOut]
    latitude: float | None
    longitude: float | None
    # Why it was not evaluated, such as "over_budget".
    outcome: str
    finished_at: datetime | None


class ReviewOut(Schema):
    """One question for the person. An office is asked about once per company and city, with
    every posting that waits on it, and with what is already known filled in."""

    id: int
    kind: str
    detail: str
    posting: PostingBrief
    # Every posting the answer settles, this one first.
    postings: list[PostingBrief]
    # What is known already: the city the postings name, and an address the company's own
    # postings quote or that is waiting for the geocoder. Empty when nothing is.
    city: str
    address: str
    # The geocoder was asked about that address and could not place it.
    address_not_found: bool
    # A place the map has under the company's name in the city, for the person to check.
    suggestion: PlaceOut | None
    # The site the office can be looked up on now, or "" when it cannot: the company has no
    # site, the map found a place, or the lookup has been made or is under way.
    look_up_on: str
    lookup: LookupOut | None
    created_at: datetime


def _street_number(address: str) -> bool:
    return any(character.isdigit() for character in address)


class OfficeIn(Schema):
    """Where the office is. With coordinates it is used at once; without, a geocoder places it
    if one is switched on, and otherwise the owner does."""

    address: Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=300)]
    city: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
    latitude: Annotated[Decimal, Field(ge=-90, le=90, max_digits=9, decimal_places=6)] | None = None
    longitude: Annotated[Decimal, Field(ge=-180, le=180, max_digits=9, decimal_places=6)] | None = (
        None
    )


def _same_question(review: NeedsReview, other: NeedsReview) -> bool:
    if review.kind != OFFICE_UNKNOWN or other.kind != OFFICE_UNKNOWN:
        return review.pk == other.pk
    company = review.posting.company_id
    city = city_of(review.posting)
    if company is None or not city:
        return review.pk == other.pk
    return other.posting.company_id == company and names_city(places_of(other.posting), city)


def _question(review: NeedsReview) -> list[NeedsReview]:
    """The open reviews one answer settles: the same company's office in the same city."""
    return [other for other in open_reviews() if _same_question(review, other)]


def _known_address(review: NeedsReview, city: str) -> tuple[str, bool]:
    """An address for the office already in hand: an office waiting to be placed, or one that
    another posting of the company quotes, which the extraction checked word for word. Also
    whether the geocoder has tried that office's address and could not place it."""
    company = review.posting.company
    if company is None or not city:
        return "", False
    waiting = unlocated_office_in(company, [city])
    if waiting is not None:
        return waiting.address, waiting.geocode_source == NOT_FOUND
    quoted = PostingExtraction.objects.filter(
        posting__company=company, prompt_version=EXTRACTION_VERSION
    ).values_list("data__office_address", flat=True)
    address = next((text for text in quoted if text and names_city([text], city)), "")
    return address, False


def _suggestion(review: NeedsReview, city: str) -> PlaceOut | None:
    company = review.posting.company
    if company is None or not city:
        return None
    search = office_search_for(company, city)
    if search is None or search.latitude is None or search.longitude is None:
        return None
    return PlaceOut(
        name=search.name,
        address=search.address,
        latitude=float(search.latitude),
        longitude=float(search.longitude),
        link=f"https://www.openstreetmap.org/{search.reference}" if search.reference else "",
    )


# A lookup still marked as under way after this long was lost with its worker; it may be asked
# for again.
LOOKUP_STALLED_AFTER = timedelta(minutes=10)


def _may_ask_again(lookup: OfficeLookup) -> bool:
    if lookup.status == LookupStatus.NOT_EVALUATED:
        return True
    stalled = timezone.now() - LOOKUP_STALLED_AFTER
    return lookup.status == LookupStatus.LOOKING and lookup.requested_at < stalled


def _lookup_out(lookup: OfficeLookup) -> LookupOut:
    found = lookup.status == LookupStatus.FOUND
    return LookupOut(
        status=lookup.status,
        domain=lookup.domain,
        address=lookup.address if found else "",
        page=lookup.page if found and on_site(lookup.page, lookup.domain) else "",
        quote=lookup.quote if found else "",
        pages=[
            PageOut(url=page["url"], title=str(page.get("title", "")))
            for page in lookup.pages
            if isinstance(page, dict)
            and isinstance(page.get("url"), str)
            and on_site(page["url"], lookup.domain)
        ],
        latitude=float(lookup.latitude) if lookup.latitude is not None else None,
        longitude=float(lookup.longitude) if lookup.longitude is not None else None,
        outcome=lookup.outcome,
        finished_at=lookup.finished_at,
    )


def _lookup(review: NeedsReview, city: str, suggested: bool) -> tuple[str, LookupOut | None]:
    """The site the office can be looked up on now ("" when not), and the lookup made."""
    company = review.posting.company
    if company is None or not city:
        return "", None
    lookup = lookup_for(company, city)
    domain = site_domain(company)
    open_to_ask = lookup is None or _may_ask_again(lookup)
    look_up_on = domain if domain and not suggested and open_to_ask else ""
    return look_up_on, _lookup_out(lookup) if lookup is not None else None


@reviews_router.get("", response=list[ReviewOut])
@demo_readable
def reviews(request: HttpRequest) -> list[ReviewOut]:
    waiting = [
        review for review in open_reviews().order_by("-created_at")[:300] if not is_settled(review)
    ]
    asked: list[ReviewOut] = []
    grouped: list[NeedsReview] = []
    for review in waiting:
        if any(_same_question(first, review) for first in grouped):
            continue
        grouped.append(review)
        office = review.kind == OFFICE_UNKNOWN
        city = city_of(review.posting) if office else ""
        mates = [o.posting for o in waiting if o.pk != review.pk and _same_question(review, o)]
        address, not_found = _known_address(review, city) if office else ("", False)
        suggestion = _suggestion(review, city) if office else None
        look_up_on, lookup = _lookup(review, city, suggestion is not None) if office else ("", None)
        asked.append(
            ReviewOut(
                id=review.pk,
                kind=review.kind,
                detail=review.detail,
                posting=_brief(review.posting),
                postings=[_brief(posting) for posting in (review.posting, *mates)],
                city=city,
                address=address,
                address_not_found=not_found,
                suggestion=suggestion,
                look_up_on=look_up_on,
                lookup=lookup,
                created_at=review.created_at,
            )
        )
        if len(asked) == 100:
            break
    return asked


def _resolve(reviews: list[NeedsReview]) -> None:
    NeedsReview.objects.filter(pk__in=[review.pk for review in reviews]).update(
        resolved_at=timezone.now()
    )


@reviews_router.post("/{int:review_id}/office", response={204: None})
@demo_denied
def add_office(request: HttpRequest, review_id: int, payload: OfficeIn) -> Status[None]:
    """Give the company an office, for everyone, and close every question it answers."""
    review = get_object_or_404(open_reviews(), pk=review_id)
    company = review.posting.company
    if company is None:
        raise HttpError(409, "This posting's company is not in the catalog.")
    if (payload.latitude is None) != (payload.longitude is None):
        raise HttpError(422, "Give both coordinates or neither.")
    located = payload.latitude is not None
    # Without coordinates the address is all the geocoder has to go on, and a word such as
    # "Unknown" would only come back as the same question, filled in with that word.
    if not located and not _street_number(payload.address):
        raise HttpError(422, "Without coordinates, give the street address with its number.")
    # An office already recorded there without coordinates is this one: completed, not
    # repeated, so that the company keeps one office per city.
    office = unlocated_office_in(company, [payload.city]) or CompanyOffice(company=company)
    office.address = payload.address
    office.city = payload.city
    office.latitude = payload.latitude
    office.longitude = payload.longitude
    # A person looked it up: recorded as such, like every other source of coordinates. Without
    # coordinates the geocoder is asked again, even about an address it could not place.
    office.geocode_source = "manual" if located else ""
    office.verified_on = timezone.localdate() if located else None
    office.save()
    answered = [
        other
        for other in open_reviews().filter(kind=OFFICE_UNKNOWN, posting__company=company)
        if names_city(places_of(other.posting), payload.city)
    ]
    _resolve([review, *answered])
    return Status(204, None)


@reviews_router.post("/{int:review_id}/look-up", response={202: LookupOut})
@demo_denied
def look_up_office(request: HttpRequest, review_id: int) -> Status[LookupOut]:
    """Have the worker look the office up on the company's own site (ADR 0057): one model call
    with web search, counted in the person's daily calls. What it finds is kept for everyone,
    and is only offered: the person still adds the office."""
    review = get_object_or_404(open_reviews().filter(kind=OFFICE_UNKNOWN), pk=review_id)
    company = review.posting.company
    city = city_of(review.posting)
    if company is None or not city:
        raise HttpError(409, "This question names no company and city to look for.")
    domain = site_domain(company)
    if not domain:
        raise HttpError(409, "The company has no site on record to look on.")
    lookup = lookup_for(company, city)
    if lookup is not None and not _may_ask_again(lookup):
        raise HttpError(409, "This office has been looked up already.")
    lookup = lookup or OfficeLookup(company=company, city=city)
    lookup.domain = domain
    lookup.status = LookupStatus.LOOKING
    lookup.requested_at = timezone.now()
    lookup.finished_at = None
    lookup.outcome = lookup.address = lookup.page = lookup.quote = ""
    lookup.pages = []
    lookup.latitude = lookup.longitude = None
    try:
        with transaction.atomic():
            lookup.save()
    except IntegrityError as clash:
        # Another person asked for the same office at the same moment.
        raise HttpError(409, "This office is being looked up already.") from clash
    user_id, lookup_id = current_user_id(), lookup.pk
    transaction.on_commit(lambda: look_up_office_task.delay(user_id, lookup_id), robust=True)
    return Status(202, _lookup_out(lookup))


@reviews_router.post("/{int:review_id}/dismiss", response={204: None})
@demo_denied
def dismiss_review(request: HttpRequest, review_id: int) -> Status[None]:
    """Skip the question: for every posting it was asked for, not only this one."""
    review = get_object_or_404(open_reviews(), pk=review_id)
    _resolve([review, *_question(review)])
    return Status(204, None)
