"""Application help's API: the analysis of an application's posting, and its tailored CVs.

``router`` is mounted under ``/applications``: everything on it belongs to one application, and
another person's application is simply not found (row-level security). ``details_router`` holds
what every CV says above the experience. Reads are open to the demo account; anything that
writes, asks the model or makes a PDF is denied to it.
"""

from __future__ import annotations

import difflib
from datetime import datetime
from typing import Annotated, Literal

from django.db import transaction
from django.http import HttpRequest
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja import Router, Schema, Status
from ninja.errors import HttpError
from pydantic import StringConstraints

from apps.accounts.demo import demo_denied, demo_readable
from apps.applications.models import Application
from apps.cv import analysis as analysing
from apps.cv import building, details, letters
from apps.cv.details import Details
from apps.cv.models import (
    AnalysisStatus,
    Answer,
    AnswerKind,
    BuildStatus,
    CoverLetter,
    CvBuild,
    CvLine,
    Decision,
    PostingAnalysis,
)
from apps.cv.tasks import (
    STALLED_AFTER,
    analyse_posting,
    bank_skills,
    draft_letter,
    propose_rewrites,
    render_build,
    render_letter,
)
from apps.experience.models import ExperienceBullet
from apps.tenancy.context import current_user_id

router = Router(tags=["application help"])
details_router = Router(tags=["application help"])

# A form asks a handful of questions; a few dozen answers cover them in two languages.
MAX_ANSWERS = 60


class EvidenceBulletOut(Schema):
    id: int
    text: str
    evidence_level: str


class AnalysedRequirementOut(Schema):
    id: str
    # The posting's own words, copied and checked. Untrusted: shown as text.
    quote: str
    importance: str
    category: str
    hands_on: bool
    verdict: str
    flags: list[str]
    bullets: list[EvidenceBulletOut]


class AnalysisOut(Schema):
    status: AnalysisStatus
    error: str
    track_id: int | None
    track_name: str
    language: str
    requirements_from: str
    requirements: list[AnalysedRequirementOut]
    # Between 0 and 1, or null when no requirement of that kind could be judged.
    coverage_must: float | None
    coverage_nice: float | None
    # Requirement ids: must-haves the bank shows nothing for, and anything left unknown.
    gaps: list[str]
    unclear: list[str]
    keywords_matched: list[str]
    keywords_missing: list[str]
    updated_at: datetime


class AnalysisIn(Schema):
    # The track to judge against; by default the one the feed matched, else the first active.
    track_id: int | None = None


def _application(application_id: int) -> Application:
    return get_object_or_404(Application, pk=application_id)


def _out(record: PostingAnalysis) -> AnalysisOut:
    seen = analysing.summary(record, analysing.bank_skills())
    cited = {bullet_id for view in seen.requirements for bullet_id in view.bullet_ids}
    bullets = {bullet.pk: bullet for bullet in ExperienceBullet.objects.filter(pk__in=cited)}
    return AnalysisOut(
        status=AnalysisStatus(record.status),
        error=record.error,
        track_id=record.track_id,
        track_name=record.track.name if record.track else "",
        language=record.language,
        requirements_from=record.requirements_from,
        requirements=[
            AnalysedRequirementOut(
                id=view.id,
                quote=view.quote,
                importance=view.importance,
                category=view.category,
                hands_on=view.hands_on,
                verdict=view.verdict,
                flags=list(view.flags),
                # A bullet removed from the bank since is no longer cited.
                bullets=[
                    EvidenceBulletOut(
                        id=bullets[bullet_id].pk,
                        text=bullets[bullet_id].text,
                        evidence_level=bullets[bullet_id].evidence_level,
                    )
                    for bullet_id in view.bullet_ids
                    if bullet_id in bullets
                ],
            )
            for view in seen.requirements
        ],
        coverage_must=seen.coverage_must,
        coverage_nice=seen.coverage_nice,
        gaps=seen.gaps,
        unclear=seen.unclear,
        keywords_matched=seen.keywords_matched,
        keywords_missing=seen.keywords_missing,
        updated_at=record.updated_at,
    )


@router.get("/{int:application_id}/analysis", response=AnalysisOut)
@demo_readable
def get_analysis(request: HttpRequest, application_id: int) -> AnalysisOut:
    record = get_object_or_404(
        PostingAnalysis.objects.select_related("track"), application=_application(application_id)
    )
    return _out(record)


@router.post("/{int:application_id}/analysis", response={202: AnalysisOut})
@demo_denied
def request_analysis(
    request: HttpRequest, application_id: int, payload: AnalysisIn
) -> Status[AnalysisOut]:
    """Read the application's posting against the bank, in the background."""
    application = _application(application_id)
    score = analysing.linked_score(application)
    track = analysing.choose_track(payload.track_id, score)
    if payload.track_id is not None and track is None:
        raise HttpError(404, "That track is not one of yours.")
    if track is None:
        raise HttpError(409, "Add a track first: requirements are judged against its evidence.")
    record = PostingAnalysis.objects.filter(application=application).first()
    if (
        record is not None
        and record.status == AnalysisStatus.PENDING
        and timezone.now() - record.updated_at < STALLED_AFTER
    ):
        raise HttpError(409, "This posting is already being read.")
    record = record or PostingAnalysis(application=application)
    record.track = track
    record.status = AnalysisStatus.PENDING
    record.error = ""
    record.save()
    user_id, analysis_id = current_user_id(), record.pk
    # After commit, so the worker sees the row; robust, so a broker that is down costs this
    # analysis (it can be asked for again), not the request.
    transaction.on_commit(lambda: analyse_posting.delay(user_id, analysis_id), robust=True)
    record.refresh_from_db()
    return Status(202, _out(record))


# --- What every CV says above the experience


@details_router.get("/details", response=Details)
@demo_readable
def get_details(request: HttpRequest) -> Details:
    return details.load()


@details_router.put("/details", response=Details)
@demo_denied
def put_details(request: HttpRequest, payload: Details) -> Details:
    return details.save(payload)


# --- Tailored CVs


class CvDiffPart(Schema):
    op: Literal["same", "added", "removed"]
    text: str


class CvSourceOut(Schema):
    id: int
    text: str
    evidence_level: str


class CvLineOut(Schema):
    id: int
    role_id: int
    role: str
    sources: list[CvSourceOut]
    # The lowest level among the sources: what the line may claim.
    evidence_level: str
    proposed: str
    # Why the rewrite may not be used (apps.cv.claims). Empty when it may.
    problems: list[str]
    requirement_ids: list[str]
    decision: Decision
    # The source words against the proposal, word by word.
    diff: list[CvDiffPart]
    may_rewrite: bool
    priority: int
    # Left out of the PDF to fit two pages.
    dropped: bool


class CvSummarySentenceOut(Schema):
    text: str
    # The bullets it names, as the build froze them.
    sources: list[CvSourceOut]


class CvSummaryOut(Schema):
    """The writer's summary for this CV, against the person's own."""

    proposed: str
    sentences: list[CvSummarySentenceOut]
    # Why the proposal may not be used (apps.cv.rewriting.check_summary). Empty when it may.
    problems: list[str]
    decision: Decision
    # The person's own summary against the proposal, word by word.
    diff: list[CvDiffPart]
    may_rewrite: bool


class CvSkillOut(Schema):
    name: str
    # On the CV's skills line; the others are tagged on its bullets and may be added.
    chosen: bool
    # Tagged on a line that is not left out. Only those reach the PDF.
    on_kept_line: bool


class CvBuildSummaryOut(Schema):
    id: int
    status: BuildStatus
    language: str
    track_name: str
    undecided: int
    pages: int | None
    document_id: int | None
    created_at: datetime
    finalised_at: datetime | None


class CvBuildOut(CvBuildSummaryOut):
    header: Details
    rewrite_outcome: str
    render_problems: list[str]
    summary: CvSummaryOut
    # The skills line in order, then every other skill tagged on the build's bullets.
    skills: list[CvSkillOut]
    lines: list[CvLineOut]


def _diff(before: str, after: str) -> list[CvDiffPart]:
    if not after:
        return []
    old, new = before.split(), after.split()
    parts: list[CvDiffPart] = []
    matcher = difflib.SequenceMatcher(None, old, new, autojunk=False)
    for op, old_start, old_end, new_start, new_end in matcher.get_opcodes():
        if op == "equal":
            parts.append(CvDiffPart(op="same", text=" ".join(old[old_start:old_end])))
            continue
        if old_end > old_start:
            parts.append(CvDiffPart(op="removed", text=" ".join(old[old_start:old_end])))
        if new_end > new_start:
            parts.append(CvDiffPart(op="added", text=" ".join(new[new_start:new_end])))
    return parts


def _line_out(line: CvLine, roles: dict[int, str], dropped: set[int]) -> CvLineOut:
    original = " ".join(source["text"] for source in line.sources)
    return CvLineOut(
        id=line.pk,
        role_id=line.role_id,
        role=roles.get(line.role_id, ""),
        sources=[
            CvSourceOut(
                id=source["id"], text=source["text"], evidence_level=source["evidence_level"]
            )
            for source in line.sources
        ],
        evidence_level=line.evidence_level,
        proposed=line.proposed,
        problems=line.problems,
        requirement_ids=line.requirement_ids,
        decision=Decision(line.decision),
        diff=_diff(original, line.proposed),
        may_rewrite=bool(line.proposed) and not line.problems,
        priority=line.priority,
        dropped=line.pk in dropped,
    )


def _summary_out(build: CvBuild, lines: list[CvLine]) -> CvSummaryOut:
    frozen = {
        source["id"]: CvSourceOut(
            id=source["id"], text=source["text"], evidence_level=source["evidence_level"]
        )
        for line in lines
        for source in line.sources
    }
    own = Details.model_validate(build.header).summary
    return CvSummaryOut(
        proposed=build.summary_proposed,
        sentences=[
            CvSummarySentenceOut(
                text=str(entry.get("text", "")),
                sources=[frozen[i] for i in entry.get("source_ids", []) if i in frozen],
            )
            for entry in build.summary_sentences
        ],
        problems=build.summary_problems,
        decision=Decision(build.summary_decision),
        diff=_diff(own, build.summary_proposed),
        may_rewrite=bool(build.summary_proposed) and not build.summary_problems,
    )


def _skills_out(build: CvBuild, lines: list[CvLine]) -> list[CvSkillOut]:
    chosen = building.chosen_skills(build, lines)
    kept = building.tagged_on(line for line in lines if line.decision != Decision.DROP)
    picked = {skill.casefold() for skill in chosen}
    others = sorted(
        (skill for key, skill in building.tagged_on(lines).items() if key not in picked),
        key=str.casefold,
    )
    return [
        *(
            CvSkillOut(name=skill, chosen=True, on_kept_line=skill.casefold() in kept)
            for skill in chosen
        ),
        *(
            CvSkillOut(name=skill, chosen=False, on_kept_line=skill.casefold() in kept)
            for skill in others
        ),
    ]


def _summary(build: CvBuild, undecided: int) -> dict[str, object]:
    return {
        "id": build.pk,
        "status": BuildStatus(build.status),
        "language": build.language,
        "track_name": build.track.name if build.track else "",
        "undecided": undecided,
        "pages": build.pages,
        "document_id": build.document_id,
        "created_at": build.created_at,
        "finalised_at": build.finalised_at,
    }


def _build_out(build: CvBuild) -> CvBuildOut:
    lines = list(build.lines.order_by("position", "id"))
    roles = {role["id"]: f"{role['title']}, {role['organisation']}" for role in build.roles}
    order = {role["id"]: index for index, role in enumerate(build.roles)}
    lines.sort(key=lambda line: (order.get(line.role_id, len(order)), line.position, line.pk))
    dropped = set(build.dropped)
    return CvBuildOut(
        **_summary(build, building.to_decide(build, lines)),  # type: ignore[arg-type]
        header=Details.model_validate(build.header),
        rewrite_outcome=build.rewrite_outcome,
        render_problems=build.render_problems,
        summary=_summary_out(build, lines),
        skills=_skills_out(build, lines),
        lines=[_line_out(line, roles, dropped) for line in lines],
    )


def _build(application_id: int, build_id: int) -> CvBuild:
    """The build, after handing back one whose worker never answered."""
    build = get_object_or_404(
        CvBuild.objects.select_related("track"),
        pk=build_id,
        application=_application(application_id),
    )
    waiting = build.status in (BuildStatus.DRAFTING, BuildStatus.RENDERING)
    if waiting and timezone.now() - build.updated_at > STALLED_AFTER:
        if build.status == BuildStatus.DRAFTING:
            build.rewrite_outcome = "stalled"
        else:
            build.render_problems = ["stalled"]
        build.status = BuildStatus.REVIEW
        build.save()
    return build


def _in_review(build: CvBuild) -> None:
    if build.status != BuildStatus.REVIEW:
        raise HttpError(409, "This CV is not waiting for your review.")


@router.get("/{int:application_id}/cv-builds", response=list[CvBuildSummaryOut])
@demo_readable
def list_builds(request: HttpRequest, application_id: int) -> list[CvBuildSummaryOut]:
    builds = CvBuild.objects.filter(application=_application(application_id)).select_related(
        "track"
    )
    return [
        CvBuildSummaryOut(
            **_summary(  # type: ignore[arg-type]
                build,
                build.lines.filter(decision=Decision.PENDING).count()
                + (build.summary_decision == Decision.PENDING),
            )
        )
        for build in builds.order_by("-created_at", "-id")
    ]


class CvBuildIn(Schema):
    # By default the posting's own language: French (Canada) for a posting in French.
    language: Literal["en-CA", "fr-CA"] | None = None


@router.post("/{int:application_id}/cv-builds", response={201: CvBuildOut})
@demo_denied
def start_build(
    request: HttpRequest, application_id: int, payload: CvBuildIn
) -> Status[CvBuildOut]:
    """Choose the bank's bullets for this posting and ask for a rewrite of each."""
    application = _application(application_id)
    analysis = (
        PostingAnalysis.objects.filter(application=application).select_related("track").first()
    )
    if analysis is None or analysis.extraction is None:
        raise HttpError(409, "Read the posting against your bank first.")
    if CvBuild.objects.filter(
        application=application,
        status__in=[BuildStatus.DRAFTING, BuildStatus.RENDERING],
        updated_at__gt=timezone.now() - STALLED_AFTER,
    ).exists():
        raise HttpError(409, "A CV for this application is already being prepared.")
    try:
        build = building.start(
            application, analysis, payload.language or building.language_for(analysis)
        )
    except building.CannotStart as reason:
        raise HttpError(409, str(reason)) from reason
    user_id, build_id = current_user_id(), build.pk
    transaction.on_commit(lambda: propose_rewrites.delay(user_id, build_id), robust=True)
    return Status(201, _build_out(build))


@router.get("/{int:application_id}/cv-builds/{int:build_id}", response=CvBuildOut)
@demo_readable
def get_build(request: HttpRequest, application_id: int, build_id: int) -> CvBuildOut:
    return _build_out(_build(application_id, build_id))


class CvBuildPatch(Schema):
    # What this one CV says above the experience, in the person's own words.
    header: Details | None = None
    # The skills line in order. Each must be tagged on one of the build's bullets.
    skills: list[str] | None = None


@router.patch("/{int:application_id}/cv-builds/{int:build_id}", response=CvBuildOut)
@demo_denied
def change_build(
    request: HttpRequest, application_id: int, build_id: int, payload: CvBuildPatch
) -> CvBuildOut:
    """Adjust what this one CV says above the experience, or its skills line."""
    build = _build(application_id, build_id)
    _in_review(build)
    lines = list(build.lines.all())
    if payload.skills is not None:
        tagged = building.tagged_on(lines)
        names = [name.strip().casefold() for name in payload.skills if name.strip()]
        if any(key not in tagged for key in names):
            raise HttpError(
                409, "Only a skill tagged on this CV's bullets can be on its skills line."
            )
        chosen = list(dict.fromkeys(tagged[key] for key in names))
        if len(chosen) > building.MAX_SKILLS:
            raise HttpError(409, f"A skills line holds at most {building.MAX_SKILLS} skills.")
        build.skills = chosen
    if payload.header is not None:
        build.header = payload.header.model_dump()
        # A sentence of the proposed summary may rest on the person's own words, so it is
        # checked again against the words as they now stand.
        building.check_summary_of(build, lines, building.vocabulary(build))
    build.save()
    return _build_out(build)


class CvDecisionIn(Schema):
    decision: Literal["rewrite", "original", "drop"]


@router.put(
    "/{int:application_id}/cv-builds/{int:build_id}/lines/{int:line_id}", response=CvBuildOut
)
@demo_denied
def decide_line(
    request: HttpRequest, application_id: int, build_id: int, line_id: int, payload: CvDecisionIn
) -> CvBuildOut:
    build = _build(application_id, build_id)
    _in_review(build)
    line = get_object_or_404(CvLine, pk=line_id, build=build)
    if payload.decision == "rewrite" and (not line.proposed or line.problems):
        raise HttpError(
            409, "This rewrite did not pass the checks: keep your own words or leave it out."
        )
    line.decision = payload.decision
    line.save(update_fields=["decision"])
    return _build_out(build)


@router.put("/{int:application_id}/cv-builds/{int:build_id}/summary", response=CvBuildOut)
@demo_denied
def decide_summary(
    request: HttpRequest, application_id: int, build_id: int, payload: CvDecisionIn
) -> CvBuildOut:
    """Open the CV with the writer's summary, the person's own, or none."""
    build = _build(application_id, build_id)
    _in_review(build)
    if payload.decision == "rewrite" and (not build.summary_proposed or build.summary_problems):
        raise HttpError(
            409, "This summary did not pass the checks: keep your own words or leave it out."
        )
    build.summary_decision = payload.decision
    build.save(update_fields=["summary_decision", "updated_at"])
    return _build_out(build)


@router.post("/{int:application_id}/cv-builds/{int:build_id}/render", response={202: CvBuildOut})
@demo_denied
def render(request: HttpRequest, application_id: int, build_id: int) -> Status[CvBuildOut]:
    """Make the PDF, once every line and the summary are decided. The worker lays it out and
    checks it."""
    build = _build(application_id, build_id)
    _in_review(build)
    lines = list(build.lines.all())
    if building.undecided(lines):
        raise HttpError(409, "Decide every line first.")
    if build.summary_decision == Decision.PENDING:
        raise HttpError(409, "Choose the summary first.")
    if not any(building.shown_texts(line) for line in lines):
        raise HttpError(409, "Every line is left out: there would be nothing to send.")
    build.status = BuildStatus.RENDERING
    build.render_problems = []
    build.save(update_fields=["status", "render_problems", "updated_at"])
    user_id = current_user_id()
    transaction.on_commit(lambda: render_build.delay(user_id, build_id), robust=True)
    return Status(202, _build_out(build))


@router.delete("/{int:application_id}/cv-builds/{int:build_id}", response={204: None})
@demo_denied
def discard_build(request: HttpRequest, application_id: int, build_id: int) -> Status[None]:
    """Remove a build. A PDF it filed stays with the application's documents."""
    _build(application_id, build_id).delete()
    return Status(204, None)


# --- Screening answers: the person's own replies to the questions application forms ask


class AnswerIn(Schema):
    kind: AnswerKind = AnswerKind.OTHER
    question: Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)] = ""
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
    language: Literal["en", "fr"] = "en"


class AnswerOut(Schema):
    id: int
    kind: AnswerKind
    question: str
    text: str
    language: str
    updated_at: datetime


@details_router.get("/answers", response=list[AnswerOut])
@demo_readable
def list_answers(request: HttpRequest) -> list[Answer]:
    return list(Answer.objects.order_by("kind", "language", "id"))


@details_router.post("/answers", response={201: AnswerOut})
@demo_denied
def add_answer(request: HttpRequest, payload: AnswerIn) -> Status[Answer]:
    if Answer.objects.count() >= MAX_ANSWERS:
        raise HttpError(409, f"Keep at most {MAX_ANSWERS} answers.")
    return Status(201, Answer.objects.create(**payload.model_dump()))


@details_router.put("/answers/{int:answer_id}", response=AnswerOut)
@demo_denied
def change_answer(request: HttpRequest, answer_id: int, payload: AnswerIn) -> Answer:
    answer = get_object_or_404(Answer, pk=answer_id)
    for name, value in payload.model_dump().items():
        setattr(answer, name, value)
    answer.save()
    return answer


@details_router.delete("/answers/{int:answer_id}", response={204: None})
@demo_denied
def delete_answer(request: HttpRequest, answer_id: int) -> Status[None]:
    get_object_or_404(Answer, pk=answer_id).delete()
    return Status(204, None)


# --- Cover letters


class LetterFlagOut(Schema):
    sentence: str
    problems: list[str]


class CoverLetterSummaryOut(Schema):
    id: int
    status: BuildStatus
    language: str
    flagged: int
    pages: int | None
    document_id: int | None
    created_at: datetime
    finalised_at: datetime | None


class CoverLetterOut(CoverLetterSummaryOut):
    header: Details
    body: str
    flags: list[LetterFlagOut]
    outcome: str
    render_problems: list[str]
    # The bullets the letter may rest on, as they were when it was started.
    sources: list[CvSourceOut]


def _letter_summary(letter: CoverLetter) -> dict[str, object]:
    return {
        "id": letter.pk,
        "status": BuildStatus(letter.status),
        "language": letter.language,
        "flagged": len(letter.flags),
        "pages": letter.pages,
        "document_id": letter.document_id,
        "created_at": letter.created_at,
        "finalised_at": letter.finalised_at,
    }


def _letter_out(letter: CoverLetter) -> CoverLetterOut:
    return CoverLetterOut(
        **_letter_summary(letter),  # type: ignore[arg-type]
        header=Details.model_validate(letter.header),
        body=letter.body,
        flags=[LetterFlagOut(**flag) for flag in letter.flags],
        outcome=letter.outcome,
        render_problems=letter.render_problems,
        sources=[
            CvSourceOut(
                id=source["id"], text=source["text"], evidence_level=source["evidence_level"]
            )
            for source in letter.sources
        ],
    )


def _letter(application_id: int, letter_id: int) -> CoverLetter:
    """The letter, after handing back one whose worker never answered."""
    letter = get_object_or_404(CoverLetter, pk=letter_id, application=_application(application_id))
    waiting = letter.status in (BuildStatus.DRAFTING, BuildStatus.RENDERING)
    if waiting and timezone.now() - letter.updated_at > STALLED_AFTER:
        if letter.status == BuildStatus.DRAFTING:
            letter.outcome = "stalled"
        else:
            letter.render_problems = ["stalled"]
        letter.status = BuildStatus.REVIEW
        letter.save()
    return letter


@router.get("/{int:application_id}/cover-letters", response=list[CoverLetterSummaryOut])
@demo_readable
def list_letters(request: HttpRequest, application_id: int) -> list[CoverLetterSummaryOut]:
    letters_ = CoverLetter.objects.filter(application=_application(application_id))
    return [
        CoverLetterSummaryOut(**_letter_summary(letter))  # type: ignore[arg-type]
        for letter in letters_.order_by("-created_at", "-id")
    ]


@router.post("/{int:application_id}/cover-letters", response={201: CoverLetterOut})
@demo_denied
def start_letter(
    request: HttpRequest, application_id: int, payload: CvBuildIn
) -> Status[CoverLetterOut]:
    """Draft a cover letter from the bullets the CV would start from and the person's words."""
    application = _application(application_id)
    analysis = (
        PostingAnalysis.objects.filter(application=application).select_related("track").first()
    )
    if analysis is None or analysis.extraction is None:
        raise HttpError(409, "Read the posting against your bank first.")
    if CoverLetter.objects.filter(
        application=application,
        status__in=[BuildStatus.DRAFTING, BuildStatus.RENDERING],
        updated_at__gt=timezone.now() - STALLED_AFTER,
    ).exists():
        raise HttpError(409, "A letter for this application is already being prepared.")
    try:
        letter = letters.start(
            application, analysis, payload.language or building.language_for(analysis)
        )
    except letters.CannotStart as reason:
        raise HttpError(409, str(reason)) from reason
    user_id, letter_id = current_user_id(), letter.pk
    transaction.on_commit(lambda: draft_letter.delay(user_id, letter_id), robust=True)
    return Status(201, _letter_out(letter))


@router.get("/{int:application_id}/cover-letters/{int:letter_id}", response=CoverLetterOut)
@demo_readable
def get_letter(request: HttpRequest, application_id: int, letter_id: int) -> CoverLetterOut:
    return _letter_out(_letter(application_id, letter_id))


class CoverLetterPatch(Schema):
    body: Annotated[str, StringConstraints(strip_whitespace=True, max_length=6000)] | None = None
    header: Details | None = None


@router.patch("/{int:application_id}/cover-letters/{int:letter_id}", response=CoverLetterOut)
@demo_denied
def change_letter(
    request: HttpRequest, application_id: int, letter_id: int, payload: CoverLetterPatch
) -> CoverLetterOut:
    """Save the person's edit. Every sentence is checked again against the letter's sources."""
    letter = _letter(application_id, letter_id)
    if letter.status != BuildStatus.REVIEW:
        raise HttpError(409, "This letter is not waiting for your review.")
    if payload.body is not None:
        letter.body = payload.body
    if payload.header is not None:
        letter.header = payload.header.model_dump()
    letter.flags = letters.flags_for_body(letter, bank_skills())
    letter.render_problems = []
    letter.save()
    return _letter_out(letter)


class LetterRenderIn(Schema):
    # That the person read every flagged sentence and stands by it as written.
    acknowledged: bool = False


@router.post(
    "/{int:application_id}/cover-letters/{int:letter_id}/render", response={202: CoverLetterOut}
)
@demo_denied
def render_cover_letter(
    request: HttpRequest, application_id: int, letter_id: int, payload: LetterRenderIn
) -> Status[CoverLetterOut]:
    letter = _letter(application_id, letter_id)
    if letter.status != BuildStatus.REVIEW:
        raise HttpError(409, "This letter is not waiting for your review.")
    if not letter.body.strip():
        raise HttpError(409, "The letter is empty.")
    if letter.flags and not payload.acknowledged:
        raise HttpError(409, "Read each flagged sentence first, and say you stand by it.")
    letter.status = BuildStatus.RENDERING
    letter.render_problems = []
    letter.save(update_fields=["status", "render_problems", "updated_at"])
    user_id = current_user_id()
    transaction.on_commit(lambda: render_letter.delay(user_id, letter_id), robust=True)
    return Status(202, _letter_out(letter))


@router.delete("/{int:application_id}/cover-letters/{int:letter_id}", response={204: None})
@demo_denied
def discard_letter(request: HttpRequest, application_id: int, letter_id: int) -> Status[None]:
    """Remove a letter. A PDF it filed stays with the application's documents."""
    _letter(application_id, letter_id).delete()
    return Status(204, None)
