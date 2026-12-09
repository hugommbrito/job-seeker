"""Ranking one person's postings: the stages, in order, each writing down what it decided.

1. **Hard filters**, on what the source and the rules give, and on what the posting's reading
   adds once somebody's judging has had it read. A posting is ruled out only on a known fact,
   and the reason is stored. A posting is ruled out only when every active track rules it out:
   a track may have filters of its own.
2. **Similarity** between each posting and each active track. The closest track wins. It only
   orders the queue for the next stage; nothing is ruled out here.

Judging is the third stage and lives in `apps.ranking.judging`.

A person's postings are the open ones from the companies they follow and from their saved
searches, and no others: nobody reads the whole catalog. A posting that repeats another through
a second source is left out; the original is the one ranked.

Network calls (the embedder) are made outside any tenant context, which is a transaction.
"""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal
from typing import Any

from django.conf import settings
from django.db.models import Q, QuerySet
from django.utils import timezone
from pgvector.django import CosineDistance

from apps.geo.distance import Point
from apps.geo.offices import office_in, point_of
from apps.llm.embeddings import Embedded, Embedder, EmbeddingFailed
from apps.llm.models import CallOutcome, LlmCall, Origin
from apps.llm.pricing import estimate_embedding
from apps.postings.models import JobPosting, SalaryOrigin
from apps.profiles.models import Focus, Profile, SavedSearch, SearchMatch, Track, Watch
from apps.profiles.settings import HardFilters, SoftSettings, TrackFilters, read
from apps.ranking import extraction as extracting
from apps.ranking import filters
from apps.ranking.evidence import evidence_for, track_text
from apps.ranking.facts import PostingFacts, Salary, facts_of
from apps.ranking.models import HiddenCompany, PostingEmbedding, PostingScore, ScoreStage
from apps.sources.linking import name_key
from apps.tenancy.context import tenant_context

logger = logging.getLogger(__name__)

EMBEDDER_TASK = "embedder"


@dataclass
class TrackView:
    id: int
    overrides: TrackFilters
    text: str
    text_hash: str
    vector: list[float] | None = None


@dataclass
class Person:
    """What the ranking needs to know of one person, read once inside their tenant context."""

    user_id: int
    hard: HardFilters
    soft: SoftSettings
    home: Point | None
    tracks: list[TrackView] = field(default_factory=list)
    company_ids: set[int] = field(default_factory=set)
    matched_ids: set[int] = field(default_factory=set)
    # By company followed: how closely (when not normal), and the person's own tags.
    focus: dict[int, str] = field(default_factory=dict)
    own_tags: dict[int, list[str]] = field(default_factory=dict)
    # Companies the person hid: by id, and by name for postings with no company in the catalog.
    hidden_company_ids: set[int] = field(default_factory=set)
    hidden_names: set[str] = field(default_factory=set)
    # Postings the person set aside, with the reason they gave (empty when none).
    dismissed: dict[int, str] = field(default_factory=dict)


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def load_person(user_id: int) -> Person:
    """In a tenant context. Raises ``pydantic.ValidationError`` when the stored weights are
    not ones the scorer knows: an unknown weight is an error, never a silent default."""
    profile = Profile.objects.filter(user_id=user_id).first()
    home = None
    if profile and profile.home_latitude is not None and profile.home_longitude is not None:
        home = Point(float(profile.home_latitude), float(profile.home_longitude))
    person = Person(
        user_id=user_id,
        hard=read(HardFilters, profile.hard if profile else {}, f"profile of {user_id}"),
        soft=SoftSettings.model_validate((profile.soft if profile else None) or {}),
        home=home,
        matched_ids=set(
            SearchMatch.objects.filter(saved_search__in=SavedSearch.objects.all()).values_list(
                "posting_id", flat=True
            )
        ),
    )
    for company_id, focus, tags in Watch.objects.values_list("company_id", "focus", "tags"):
        person.company_ids.add(company_id)
        if focus != Focus.NORMAL:
            person.focus[company_id] = focus
        if tags:
            person.own_tags[company_id] = list(tags)
    for company_id, hidden_key in HiddenCompany.objects.values_list("company_id", "name_key"):
        person.hidden_names.add(hidden_key)
        if company_id is not None:
            person.hidden_company_ids.add(company_id)
    person.dismissed = dict(
        PostingScore.objects.filter(dismissed_at__isnull=False).values_list(
            "posting_id", "dismissed_reason"
        )
    )
    for track in Track.objects.filter(active=True).order_by("id"):
        text = track_text(track, evidence_for(track))
        current = (
            track.embedding is not None
            and track.embedding_text_hash == _hash(text)
            and track.embedding_dimensions == settings.EMBEDDING_DIMENSIONS
        )
        person.tracks.append(
            TrackView(
                id=track.pk,
                overrides=read(TrackFilters, track.filter_overrides, f"track {track.pk}"),
                text=text,
                text_hash=_hash(text),
                vector=[float(value) for value in track.embedding] if current else None,
            )
        )
    return person


def visible_postings(person: Person) -> QuerySet[JobPosting]:
    """The open postings this person may see, each once: originals, not their repeats."""
    return (
        JobPosting.objects.filter(closed_at__isnull=True, canonical_posting__isnull=True)
        .filter(Q(company_id__in=person.company_ids) | Q(pk__in=person.matched_ids))
        .select_related("company")
        .prefetch_related("company__offices")
    )


def within_reach() -> Q:
    """In a tenant context: a filter on scores, for the postings this person can see today.

    A score outlives what brought its posting: the company can be unfollowed, the search
    deleted, the posting found to repeat another. The row is kept, with whatever the person
    said about the posting, and counts again if they follow the company again. Meanwhile it is
    not shown, not announced, and above all not judged: that would be paying for a verdict on
    something the person asked not to see.
    """
    brought = Q(posting__company_id__in=Watch.objects.values("company_id")) | Q(
        posting_id__in=SearchMatch.objects.values("posting_id")
    )
    return brought & Q(posting__canonical_posting__isnull=True)


def with_office(facts: PostingFacts, posting: JobPosting) -> PostingFacts:
    """Add the office, when it is the company's one located office in the posting's city."""
    if posting.company is not None and facts.workplace_type != "remote":
        office = office_in(posting.company, facts.places)
        facts.office = point_of(office) if office is not None else None
    return facts


def facts_with(
    posting: JobPosting, extraction: dict[str, Any], default_currency: str
) -> PostingFacts:
    """The posting's facts with what the extraction adds. Structured fields stay in front."""
    facts = with_office(facts_of(posting, default_currency), posting)
    if facts.seniority is None and extraction["seniority"] != "unknown":
        facts.seniority = extraction["seniority"]
    facts.days_on_site = extraction["onsite_days_per_week"]
    # A reading made before the limit was asked for has none: unknown, which rules nothing out.
    facts.years_max = extraction.get("years_max")
    low, high = extraction["salary_min"], extraction["salary_max"]
    if posting.salary_origin != SalaryOrigin.STRUCTURED and (low is not None or high is not None):
        facts.salary = Salary(
            Decimal(str(low)) if low is not None else None,
            Decimal(str(high)) if high is not None else None,
            extraction["salary_currency"] or default_currency,
            extraction["salary_period"],
            "text",
        )
    return facts


def facts_now(
    posting: JobPosting, reading: dict[str, Any] | None, default_currency: str
) -> PostingFacts:
    """What the filters go on today: the posting's reading once it has one, its own fields
    until then."""
    if reading is None:
        return with_office(facts_of(posting, default_currency=default_currency), posting)
    return facts_with(posting, reading, default_currency)


def dismissal(reason: str) -> dict[str, str]:
    """The stored reason for a posting the person set aside, with theirs when they gave one."""
    return {"reason": "dismissed", "why": reason} if reason else {"reason": "dismissed"}


def filter_for(person: Person, facts: PostingFacts) -> tuple[filters.FilterResult, list[int]]:
    """Run the hard filters once per active track; return the outcome and the tracks it passed.

    A posting is ruled out only if every track rules it out. With no track, the profile's own
    filters decide. The person's own choices come first: a posting they set aside, then a
    company they hid.
    """
    if facts.posting_id in person.dismissed:
        return filters.FilterResult(rejections=[dismissal(person.dismissed[facts.posting_id])]), []
    if facts.company_id in person.hidden_company_ids or (
        facts.company_name and name_key(facts.company_name) in person.hidden_names
    ):
        return filters.FilterResult(rejections=[{"reason": "hidden_company"}]), []
    if not person.tracks:
        return filters.apply(facts, person.hard, person.home), []
    outcomes = [
        (
            track.id,
            filters.apply(facts, filters.effective(person.hard, track.overrides), person.home),
        )
        for track in person.tracks
    ]
    passing = [track_id for track_id, outcome in outcomes if not outcome.rejections]
    if passing:
        kept = next(outcome for track_id, outcome in outcomes if track_id == passing[0])
        return kept, passing
    # Ruled out for every track: every distinct reason is kept.
    merged = filters.FilterResult()
    for _track_id, outcome in outcomes:
        for rejection in outcome.rejections:
            if rejection not in merged.rejections:
                merged.rejections.append(rejection)
    return merged, []


# --- Embeddings


def _texts_left(user_id: int) -> int:
    """In a tenant context: how many more texts may be embedded for this person today."""
    since = timezone.now() - timedelta(days=1)
    used = sum(
        LlmCall.objects.filter(task=EMBEDDER_TASK, created_at__gte=since).values_list(
            "entity_id", flat=True
        )
    )
    return max(0, settings.EMBEDDINGS_DAILY_TEXTS_PER_USER - used)


def _record(user_id: int, texts: int, result: Embedded | None, error: str = "") -> None:
    """Keep the request with the rest of the model calls: its size, its cost, how it ended."""
    with tenant_context(user_id):
        LlmCall.objects.create(
            task=EMBEDDER_TASK,
            origin=Origin.AUTOMATIC,
            entity_type="embedding_batch",
            # How many texts were sent: what the day's allowance counts.
            entity_id=texts,
            prompt_version=f"{settings.EMBEDDING_ALIAS}:{settings.EMBEDDING_DIMENSIONS}",
            input_hash=_hash(f"{timezone.now().isoformat()}:{texts}"),
            model=result.model if result else "",
            outcome=CallOutcome.OK if result else CallOutcome.ERROR,
            error=error,
            input_tokens=result.tokens if result else 0,
            estimated_cost_usd=estimate_embedding(result.model, result.tokens) if result else None,
        )


def _embed(user_id: int, embedder: Embedder, texts: list[str]) -> list[list[float]] | None:
    """Embed a batch for a person, recorded either way. None when the request failed."""
    try:
        result = embedder.embed(texts)
    except EmbeddingFailed as failed:
        _record(user_id, len(texts), None, failed.reason)
        logger.warning("embedding failed for user %s: %s", user_id, failed.reason)
        return None
    _record(user_id, len(texts), result)
    return result.vectors


def posting_text(posting: JobPosting) -> str:
    return f"{posting.title}\n\n{posting.description_text}"


def embed_tracks(person: Person, embedder: Embedder) -> int | None:
    """Give every track that lacks a current vector one.

    Returns how many texts were sent, or None when the request failed.
    """
    stale = [track for track in person.tracks if track.vector is None and track.text.strip()]
    if not stale:
        return 0
    vectors = _embed(person.user_id, embedder, [track.text for track in stale])
    if vectors is None:
        return None
    with tenant_context(person.user_id):
        for track, vector in zip(stale, vectors, strict=True):
            track.vector = vector
            Track.objects.filter(pk=track.id).update(
                embedding=vector,
                embedding_model=settings.EMBEDDING_ALIAS,
                embedding_dimensions=settings.EMBEDDING_DIMENSIONS,
                embedding_text_hash=track.text_hash,
            )
    return len(stale)


def embed_postings(person: Person, embedder: Embedder, posting_ids: list[int], budget: int) -> int:
    """Embed the postings that have no current vector, up to ``budget``. Returns how many."""
    done = 0
    dimensions = settings.EMBEDDING_DIMENSIONS
    current = dict(
        PostingEmbedding.objects.filter(
            posting_id__in=posting_ids, dimensions=dimensions
        ).values_list("posting_id", "content_hash")
    )
    waiting = [
        posting
        for posting in JobPosting.objects.filter(pk__in=posting_ids).order_by("-first_seen_at")
        if current.get(posting.pk) != posting.content_hash
    ][:budget]
    size = settings.EMBEDDING_BATCH_SIZE
    for start in range(0, len(waiting), size):
        batch = waiting[start : start + size]
        vectors = _embed(person.user_id, embedder, [posting_text(posting) for posting in batch])
        if vectors is None:
            break
        for posting, vector in zip(batch, vectors, strict=True):
            PostingEmbedding.objects.update_or_create(
                posting=posting,
                dimensions=dimensions,
                defaults={
                    "model": settings.EMBEDDING_ALIAS,
                    "content_hash": posting.content_hash,
                    "embedding": vector,
                },
            )
        done += len(batch)
    return done


def similarities(person: Person, allowed: dict[int, list[int]]) -> dict[int, tuple[int, float]]:
    """For each posting with a vector: the closest track among those that did not rule it
    out, and how close. ``allowed`` maps a posting to those tracks."""
    best: dict[int, tuple[int, float]] = {}
    for track in person.tracks:
        if track.vector is None:
            continue
        rows = (
            PostingEmbedding.objects.filter(
                posting_id__in=allowed, dimensions=settings.EMBEDDING_DIMENSIONS
            )
            .annotate(distance=CosineDistance("embedding", track.vector))
            .values_list("posting_id", "distance")
        )
        for posting_id, distance in rows:
            if track.id not in allowed[posting_id]:
                continue
            similarity = round(1 - float(distance), 6)
            if posting_id not in best or similarity > best[posting_id][1]:
                best[posting_id] = (track.id, similarity)
    return best


def rank(user_id: int, embedder: Embedder | None) -> dict[str, int]:
    """Stages 1 and 2 for one person. Call it outside any tenant context."""
    counts = {"postings": 0, "eliminated": 0, "passed": 0, "embedded": 0, "compared": 0}
    with tenant_context(user_id):
        person = load_person(user_id)
        budget = _texts_left(user_id)

    postings = list(visible_postings(person))
    # A posting that judging had read is filtered on what the reading said, as judging did.
    # On its own fields alone it would pass again here on every run, come back to the front of
    # the queue and be ruled out again there, in the place of one still waiting to be judged.
    readings = extracting.stored_for(postings)
    currency = settings.DEFAULT_CURRENCY
    decisions: dict[int, tuple[filters.FilterResult, list[int]]] = {}
    for posting in postings:
        facts = facts_now(posting, readings.get(posting.pk), currency)
        decisions[posting.pk] = filter_for(person, facts)
    counts["postings"] = len(decisions)
    passed = [
        posting_id for posting_id, (outcome, _) in decisions.items() if not outcome.rejections
    ]
    counts["passed"] = len(passed)
    counts["eliminated"] = len(decisions) - len(passed)

    with tenant_context(user_id):
        existing = {score.posting_id: score for score in PostingScore.objects.all()}
        for posting_id, (outcome, _passing) in decisions.items():
            score = existing.get(posting_id) or PostingScore(posting_id=posting_id)
            score.eliminated = bool(outcome.rejections)
            score.eliminations = outcome.rejections
            score.reviews = outcome.reviews
            if score.eliminated:
                # What an earlier run concluded no longer stands for a posting now ruled out.
                score.stage = ScoreStage.FILTERED
                score.score = None
            score.save()

    if embedder is None or not person.tracks or not passed:
        return counts
    sent = embed_tracks(person, embedder)
    if sent is None:
        return counts
    counts["embedded"] = embed_postings(person, embedder, passed, max(0, budget - sent))

    closest = similarities(person, {posting_id: decisions[posting_id][1] for posting_id in passed})
    counts["compared"] = len(closest)
    with tenant_context(user_id):
        for score in PostingScore.objects.filter(posting_id__in=closest):
            score.track_id, score.similarity = closest[score.posting_id]
            if score.stage == ScoreStage.FILTERED:
                score.stage = ScoreStage.EMBEDDED
            score.save(update_fields=["track", "similarity", "stage", "updated_at"])
    return counts
