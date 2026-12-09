"""Posting analysis: a posting's requirements and keywords against the person's bank.

Two readings make an analysis, both made by the same tasks the ranking uses and held by the same
checks (``apps.ranking.extraction.verify`` and ``apps.ranking.judging.check``): what the posting
asks for, each requirement with its words; and a verdict on each against the evidence of one
track, citing the bullets it rests on. When the application was saved from the feed and the
ranking already read and judged the same text for the same track, both are reused and nothing is
asked.

What the person sees is worked out in code from those two (``summary``): coverage of the
must-haves and of the nice-to-haves (met 1, partial 0.5, missing 0, unknown left out, as the
score counts them), the gaps, and the posting's tools split into the ones the bank names and the
ones it does not.

The posting text is the application's own frozen copy, and it is untrusted: the model reads it
with no tools and returns only checked data.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Any

from apps.applications.models import Application
from apps.cv.models import PostingAnalysis, RequirementsFrom
from apps.experience.models import ExperienceBullet
from apps.llm.models import CallOutcome, Origin
from apps.llm.service import ModelTask, TaskResult, run_task
from apps.postings.models import JobPosting, SalaryOrigin
from apps.profiles.models import Track
from apps.ranking import extraction as extracting
from apps.ranking import judging
from apps.ranking.evidence import RoleEvidence
from apps.ranking.extraction import Extracted
from apps.ranking.judging import FitVerdict
from apps.ranking.models import PostingScore, ScoreStage

# Words that say which language a posting is in, when its source did not.
_ENGLISH = frozenset(
    [
        "the",
        "and",
        "you",
        "we",
        "our",
        "for",
        "with",
        "to",
        "of",
        "in",
        "is",
        "are",
        "will",
        "be",
        "this",
        "your",
        "an",
        "on",
        "as",
    ]
)
_FRENCH = frozenset(
    [
        "le",
        "la",
        "les",
        "des",
        "et",
        "vous",
        "nous",
        "notre",
        "pour",
        "avec",
        "de",
        "du",
        "en",
        "est",
        "une",
        "un",
        "sur",
        "dans",
        "votre",
        "au",
        "aux",
    ]
)
_WORD = re.compile(r"[a-zà-ÿ’']+")


def guess_language(text: str) -> str:
    """ "en" or "fr" from the commonest small words; "" when there are too few to tell."""
    words = _WORD.findall(text.lower())
    english = sum(word in _ENGLISH for word in words)
    french = sum(word in _FRENCH for word in words)
    if english + french < 10:
        return ""
    return "fr" if french > english else "en"


def posting_of(application: Application) -> JobPosting:
    """The application's copy of the posting, in the shape the readings take. Never saved."""
    snapshot = application.posting_snapshot or {}
    return JobPosting(
        title=snapshot.get("title") or application.role_title,
        description_text=snapshot.get("description") or "",
        # The copy's own pay fields are not compared: only what the text says is read.
        salary_origin=SalaryOrigin.NONE,
        ai_screening=snapshot.get("ai_screening") or "unknown",
    )


def content_hash(posting: JobPosting) -> str:
    return hashlib.sha256(f"{posting.title}\n{posting.description_text}".encode()).hexdigest()


def language_of(application: Application, posting: JobPosting) -> str:
    stated = (application.posting_snapshot or {}).get("language") or ""
    if stated[:2] in ("en", "fr"):
        return stated[:2]
    return guess_language(posting.description_text) or "en"


def linked_score(application: Application) -> PostingScore | None:
    """In a tenant context: the feed's score of the posting this application was saved from."""
    return (
        PostingScore.objects.filter(application=application)
        .select_related("posting", "track")
        .first()
    )


def choose_track(requested: int | None, score: PostingScore | None) -> Track | None:
    """In a tenant context: the track asked for, else the one the feed matched, else the first
    active one."""
    if requested is not None:
        return Track.objects.filter(pk=requested).first()
    if score is not None and score.track is not None:
        return score.track
    return Track.objects.filter(active=True).order_by("id").first()


@dataclass
class Reading:
    outcome: str
    data: dict[str, Any] | None = None
    source: str = ""


def _same_text(score: PostingScore | None, posting: JobPosting) -> bool:
    return (
        score is not None
        and " ".join(score.posting.description_text.split())
        == " ".join(posting.description_text.split())
        and bool(posting.description_text.strip())
    )


def read_requirements(
    user_id: int, application_id: int, posting: JobPosting, score: PostingScore | None
) -> Reading:
    """The posting's requirements: the feed's shared reading of the same text, or a new one.
    Call it outside any tenant context."""
    if score is not None and _same_text(score, posting):
        stored = extracting.stored(score.posting)
        if stored is not None:
            return Reading(CallOutcome.OK, stored.data, RequirementsFrom.CATALOG)
    result: TaskResult[Extracted] = run_task(
        user_id=user_id,
        task=extracting.POSTING_EXTRACTION,
        entity=("application", application_id),
        origin=Origin.ASKED,
        content=extracting.model_input(posting),
    )
    if result.outcome != CallOutcome.OK or result.output is None:
        return Reading(result.outcome)
    return Reading(
        CallOutcome.OK, extracting.verify(result.output, posting), RequirementsFrom.APPLICATION
    )


def reusable_verdicts(
    score: PostingScore | None, requirements: Reading, track_id: int
) -> dict[str, Any] | None:
    """The feed's verdicts, when they were given on the very reading used here (so the
    requirement ids are the same ones) and for the same track."""
    if (
        score is not None
        and requirements.source == RequirementsFrom.CATALOG
        and score.stage == ScoreStage.JUDGED
        and score.prompt_version in judging.STANDING_VERSIONS
        and score.track_id == track_id
        and score.verdicts is not None
    ):
        verdicts: dict[str, Any] = score.verdicts
        return verdicts
    return None


def judge(
    user_id: int,
    analysis_id: int,
    posting: JobPosting,
    extraction: dict[str, Any],
    track_name: str,
    evidence: list[RoleEvidence],
) -> Reading:
    task = ModelTask(
        name="fit-judge",
        prompt_version=judging.PROMPT_VERSION,
        system=judging.rubric_with(evidence, track_name),
        output=FitVerdict,
    )
    result: TaskResult[FitVerdict] = run_task(
        user_id=user_id,
        task=task,
        entity=("posting_analysis", analysis_id),
        origin=Origin.ASKED,
        content=judging.judge_input(posting, extraction),
    )
    if result.outcome != CallOutcome.OK or result.output is None:
        return Reading(result.outcome)
    return Reading(
        CallOutcome.OK,
        judging.check(result.output, posting, extraction, evidence),
        RequirementsFrom.APPLICATION,
    )


# --- What the person sees


@dataclass(frozen=True)
class RequirementView:
    id: str
    quote: str
    importance: str
    category: str
    hands_on: bool
    verdict: str
    flags: tuple[str, ...]
    bullet_ids: tuple[int, ...]


@dataclass(frozen=True)
class Summary:
    requirements: list[RequirementView]
    coverage_must: float | None
    coverage_nice: float | None
    gaps: list[str]
    unclear: list[str]
    keywords_matched: list[str]
    keywords_missing: list[str]


_CREDIT = {"met": 1.0, "partial": 0.5, "missing": 0.0}


def _coverage(views: list[RequirementView], importance: str) -> float | None:
    credits = [
        _CREDIT[view.verdict]
        for view in views
        if view.importance == importance and view.verdict in _CREDIT
    ]
    return round(sum(credits) / len(credits), 3) if credits else None


def bank_skills() -> frozenset[str]:
    """In a tenant context: every skill named on a bullet of the bank, folded."""
    return frozenset(
        skill.casefold()
        for skills in ExperienceBullet.objects.values_list("skills", flat=True)
        for skill in skills
    )


def summary(analysis: PostingAnalysis, skills: frozenset[str]) -> Summary:
    extraction = analysis.extraction or {}
    verdicts = {
        entry["requirement_id"]: entry
        for entry in (analysis.verdicts or {}).get("requirements", [])
    }
    views = []
    for requirement in extraction.get("requirements", []):
        verdict = verdicts.get(requirement["id"])
        views.append(
            RequirementView(
                id=requirement["id"],
                quote=requirement["quote"],
                importance=requirement["importance"],
                category=requirement["category"],
                hands_on=requirement["hands_on"],
                verdict=verdict["verdict"] if verdict else "unknown",
                flags=tuple(verdict["flags"]) if verdict else ("not_judged",),
                bullet_ids=tuple(verdict["bullet_ids"]) if verdict else (),
            )
        )
    stack = extraction.get("stack", [])
    return Summary(
        requirements=views,
        coverage_must=_coverage(views, "must"),
        coverage_nice=_coverage(views, "nice"),
        gaps=[view.id for view in views if view.importance == "must" and view.verdict == "missing"],
        unclear=[view.id for view in views if view.verdict == "unknown"],
        keywords_matched=[term for term in stack if term.casefold() in skills],
        keywords_missing=[term for term in stack if term.casefold() not in skills],
    )
