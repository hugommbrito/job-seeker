"""Labels: what the person says of a posting, given without seeing what the ranking said.

The labelling screen shows a sample drawn evenly from three places a posting can stand: ruled
out by a filter, passed and not judged, and judged. Sampling only the top of the feed would
measure the judge and never the filters, which is where a good posting disappears quietly.

Within each place, a posting the person already answered comes first: one they saved to their
board, or set aside for a reason about the posting itself (ADR 0066). Those answers say which
postings the ranking may have placed wrong; the label, given blind, says how wrong.

Nothing here returns a score or a verdict. A label given while looking at the ranking's own
answer would agree with it, and the evaluation would then measure nothing.
"""

from __future__ import annotations

import hashlib
from datetime import datetime
from typing import Annotated, Any, Literal

from django.db.models import Case, F, IntegerField, Q, QuerySet, Value, When
from django.http import HttpRequest
from django.shortcuts import get_object_or_404
from ninja import Field, Query, Router, Schema, Status
from ninja.errors import HttpError
from pydantic import StringConstraints

from apps.accounts.demo import demo_denied, demo_readable
from apps.ranking.api import PostingBrief, _brief
from apps.ranking.extraction import PROMPT_VERSION as EXTRACTION_VERSION
from apps.ranking.models import (
    DismissReason,
    GoldenLabel,
    PostingExtraction,
    PostingScore,
    ScoreStage,
    Stratum,
)

router = Router(tags=["labels"])

LabelVerdict = Literal["met", "partial", "missing"]


class LabelledRequirement(Schema):
    requirement_id: str
    # The posting's own words. Untrusted text: rendered as text.
    quote: str
    verdict: LabelVerdict


class LabelOut(Schema):
    fit: int
    requirements: list[LabelledRequirement]
    note: str
    updated_at: datetime


class MustHave(Schema):
    id: str
    quote: str


class SampleItem(Schema):
    # The id of the person's own score row, as in the feed.
    id: int
    posting: PostingBrief
    # The posting's text. Untrusted: rendered as text.
    description_text: str
    stratum: Stratum
    must_haves: list[MustHave]
    label: LabelOut | None


class SampleOut(Schema):
    items: list[SampleItem]
    # How many labels each place has, and how many the sample asks of each.
    labelled: dict[str, int]
    per_stratum: int


class RequirementIn(Schema):
    requirement_id: Annotated[str, StringConstraints(min_length=1, max_length=8)]
    verdict: LabelVerdict


class LabelIn(Schema):
    fit: Annotated[int, Field(ge=1, le=5)]
    requirements: Annotated[list[RequirementIn], Field(max_length=40)] = []
    note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = ""


def _was_judged(score: PostingScore) -> bool:
    # A ranking run takes the stage and the score off a posting ruled out; the verdicts stay.
    return score.verdicts is not None and score.judged_at is not None


def stratum_of(score: PostingScore) -> Stratum:
    if score.dismissed_at is not None:
        # Set aside by the person, not ruled out by a filter: where the ranking had it.
        return Stratum.JUDGED if _was_judged(score) else Stratum.NOT_JUDGED
    if score.eliminated:
        return Stratum.RULED_OUT
    return Stratum.JUDGED if score.stage == ScoreStage.JUDGED else Stratum.NOT_JUDGED


# The person already answered: they saved it, or set it aside for something about the posting.
ANSWERED = Q(application__isnull=False) | (
    Q(dismissed_at__isnull=False) & ~Q(dismissed_reason=DismissReason.COMPANY)
)
SET_ASIDE_JUDGED = Q(dismissed_at__isnull=False, verdicts__isnull=False, judged_at__isnull=False)
ANSWERED_FIRST = Case(When(ANSWERED, then=Value(0)), default=Value(1), output_field=IntegerField())


def _scores() -> QuerySet[PostingScore]:
    # A snippet is not a posting: there is nothing to judge a fit on.
    return PostingScore.objects.filter(posting__description_is_snippet=False).select_related(
        "posting", "posting__company"
    )


def _shuffled(scores: list[PostingScore]) -> list[PostingScore]:
    """A fixed order that favours no date and no score: the same sample on every visit."""
    return sorted(
        scores, key=lambda score: hashlib.sha256(str(score.posting_id).encode()).hexdigest()
    )


def _candidates(stratum: Stratum, limit: int) -> list[PostingScore]:
    scores = _scores().filter(posting__closed_at__isnull=True)
    if stratum == Stratum.JUDGED:
        judged = scores.filter(Q(eliminated=False, stage=ScoreStage.JUDGED) | SET_ASIDE_JUDGED)
        return list(judged.order_by(ANSWERED_FIRST, F("score").desc(nulls_last=True), "id")[:limit])
    if stratum == Stratum.RULED_OUT:
        ruled_out = [
            score
            for score in scores.filter(eliminated=True, dismissed_at__isnull=True)
            # Hidden by the person's own choice: there is no filter to check there.
            if not any(entry.get("reason") == "hidden_company" for entry in score.eliminations)
        ]
        return _shuffled(ruled_out)[:limit]
    waiting = scores.filter(
        (Q(eliminated=False) & ~Q(stage=ScoreStage.JUDGED))
        | (Q(dismissed_at__isnull=False) & ~SET_ASIDE_JUDGED)
    )
    answered, others = waiting.filter(ANSWERED), waiting.exclude(ANSWERED)
    return (_shuffled(list(answered)) + _shuffled(list(others)))[:limit]


def _must_haves(posting_ids: list[int]) -> dict[int, list[dict[str, str]]]:
    found = PostingExtraction.objects.filter(
        posting_id__in=posting_ids, prompt_version=EXTRACTION_VERSION
    ).values_list("posting_id", "data")
    return {
        posting_id: [
            {"id": requirement["id"], "quote": requirement["quote"]}
            for requirement in data["requirements"]
            if requirement["importance"] == "must"
        ]
        for posting_id, data in found
    }


def _label_out(label: GoldenLabel) -> LabelOut:
    return LabelOut(
        fit=label.fit,
        requirements=[LabelledRequirement(**entry) for entry in label.requirements],
        note=label.note,
        updated_at=label.updated_at,
    )


@router.get("/sample", response=SampleOut)
@demo_readable
def sample(
    request: HttpRequest,
    size: Annotated[int, Query(ge=6, le=90)] = 45,
) -> SampleOut:
    """What to label: every posting already labelled, then enough of each place to fill it."""
    per_stratum = size // 3
    labels = {label.posting_id: label for label in GoldenLabel.objects.all()}
    labelled_scores = {
        score.posting_id: score for score in _scores().filter(posting_id__in=list(labels))
    }
    chosen: list[tuple[PostingScore, Stratum]] = []
    counts = dict.fromkeys(Stratum.values, 0)
    for posting_id, label in sorted(labels.items(), key=lambda pair: pair[1].created_at):
        if posting_id in labelled_scores:
            chosen.append((labelled_scores[posting_id], Stratum(label.stratum)))
        counts[label.stratum] += 1
    fresh: list[tuple[PostingScore, Stratum]] = []
    for stratum in Stratum:
        room = per_stratum - counts[stratum]
        unlabelled = [
            score
            for score in _candidates(stratum, per_stratum + len(labels))
            if score.posting_id not in labels
        ]
        fresh.extend((score, stratum) for score in unlabelled[: max(0, room)])
    # Mixed together: a list in three blocks would say where each posting stood.
    mixed = {score.pk: stratum for score, stratum in fresh}
    chosen.extend((score, mixed[score.pk]) for score in _shuffled([score for score, _ in fresh]))

    must_haves = _must_haves([score.posting_id for score, _ in chosen])
    return SampleOut(
        items=[
            SampleItem(
                id=score.pk,
                posting=_brief(score.posting),
                description_text=score.posting.description_text,
                stratum=stratum,
                must_haves=[MustHave(**entry) for entry in must_haves.get(score.posting_id, [])],
                label=_label_out(labels[score.posting_id]) if score.posting_id in labels else None,
            )
            for score, stratum in chosen
        ],
        labelled=counts,
        per_stratum=per_stratum,
    )


def _score(score_id: int) -> PostingScore:
    return get_object_or_404(_scores(), pk=score_id)


@router.put("/{int:score_id}", response=LabelOut)
@demo_denied
def give_label(request: HttpRequest, score_id: int, payload: LabelIn) -> LabelOut:
    score = _score(score_id)
    must_haves = _must_haves([score.posting_id]).get(score.posting_id, [])
    asked = {entry["id"]: entry["quote"] for entry in must_haves}
    unknown = sorted({entry.requirement_id for entry in payload.requirements} - set(asked))
    if unknown:
        raise HttpError(422, f"Not a must-have of this posting: {', '.join(unknown)}.")
    # The words are the posting's, taken from what was read of it: never from the request.
    verdicts: dict[str, dict[str, Any]] = {
        entry.requirement_id: {
            "requirement_id": entry.requirement_id,
            "quote": asked[entry.requirement_id],
            "verdict": entry.verdict,
        }
        for entry in payload.requirements
    }
    given = {"fit": payload.fit, "requirements": list(verdicts.values()), "note": payload.note}
    label, _created = GoldenLabel.objects.update_or_create(
        posting=score.posting,
        defaults=given,
        # Where it stood when it was first labelled. A later run of the ranking does not move it.
        create_defaults={**given, "stratum": stratum_of(score)},
    )
    return _label_out(label)


@router.delete("/{int:score_id}", response={204: None})
@demo_denied
def remove_label(request: HttpRequest, score_id: int) -> Status[None]:
    score = _score(score_id)
    get_object_or_404(GoldenLabel, posting=score.posting).delete()
    return Status(204, None)
