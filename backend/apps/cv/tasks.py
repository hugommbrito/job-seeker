"""Background work for application help: reading a posting against the bank, proposing the
rewrites of a tailored CV, making its PDF, and reading and answering a form's questions."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from celery import shared_task
from django.utils import timezone

from apps.cv import analysis as analysing
from apps.cv import answering, building, letters, questions, rewriting
from apps.cv.answering import FormAnswers
from apps.cv.claims import Source
from apps.cv.document import Language
from apps.cv.letters import Letter
from apps.cv.models import (
    AnalysisStatus,
    ApplicationForm,
    BuildStatus,
    CoverLetter,
    CvBuild,
    FormJob,
    PostingAnalysis,
)
from apps.cv.pdf import RenderError
from apps.cv.questions import ReadForm
from apps.cv.rewriting import OwnWords, Rewrite, SummarySentence
from apps.experience.models import ExperienceBullet
from apps.llm.models import CallOutcome, Origin
from apps.llm.service import TaskResult, run_task
from apps.ranking.evidence import evidence_for
from apps.tenancy.context import tenant_context

# An analysis still being read after this long was never picked up, or its worker was stopped.
# It can then be asked for again.
STALLED_AFTER = timedelta(minutes=15)


def _finish(user_id: int, analysis_id: int, **fields: Any) -> None:
    with tenant_context(user_id):
        # Only while it is still being read: one asked for again meanwhile is left alone.
        PostingAnalysis.objects.filter(pk=analysis_id, status=AnalysisStatus.PENDING).update(
            updated_at=timezone.now(), **fields
        )


# Two model calls of up to two minutes each, so longer limits than the worker's defaults.
@shared_task(name="cv.analyse_posting", soft_time_limit=6 * 60, time_limit=7 * 60)
def analyse_posting(user_id: int, analysis_id: int) -> None:
    with tenant_context(user_id):
        record = (
            PostingAnalysis.objects.filter(pk=analysis_id, status=AnalysisStatus.PENDING)
            .select_related("application", "track")
            .first()
        )
        if record is None:
            return
        application = record.application
        posting = analysing.posting_of(application)
        facts = {
            "content_hash": analysing.content_hash(posting),
            "language": analysing.language_of(application, posting),
        }
        if not posting.description_text.strip():
            _finish(
                user_id, analysis_id, status=AnalysisStatus.NOT_EVALUATED, error="no_text", **facts
            )
            return
        track = record.track
        if track is None:
            _finish(
                user_id,
                analysis_id,
                status=AnalysisStatus.NOT_EVALUATED,
                error="no_tracks",
                **facts,
            )
            return
        score = analysing.linked_score(application)
        track_id, track_name, evidence = track.pk, track.name, evidence_for(track)

    # The model calls happen outside any tenant context, which is an open transaction.
    requirements = analysing.read_requirements(user_id, application.pk, posting, score)
    if requirements.data is None:
        _finish(
            user_id,
            analysis_id,
            status=AnalysisStatus.NOT_EVALUATED,
            error=requirements.outcome[:32],
            **facts,
        )
        return
    if not requirements.data.get("requirements"):
        # Nothing to judge, and "ready" with nothing in it would say nothing at all (rule 2).
        # Either the text asks for nothing (a closed posting's page, a careers page's frame), or
        # every quote the model gave was missing from the text and was dropped.
        dropped = "requirements" in requirements.data.get("issues", [])
        _finish(
            user_id,
            analysis_id,
            status=AnalysisStatus.NOT_EVALUATED,
            error="quotes_not_found" if dropped else "no_requirements",
            extraction=requirements.data,
            requirements_from=requirements.source,
            **facts,
        )
        return
    verdicts = analysing.reusable_verdicts(score, requirements, track_id)
    error = ""
    if verdicts is None:
        judged = analysing.judge(
            user_id, analysis_id, posting, requirements.data, track_name, evidence
        )
        verdicts, error = judged.data, ("" if judged.data is not None else judged.outcome)
    # The requirements are kept even when judging them failed: they are worth reading alone.
    _finish(
        user_id,
        analysis_id,
        status=AnalysisStatus.READY if verdicts is not None else AnalysisStatus.NOT_EVALUATED,
        error=error[:32],
        extraction=requirements.data,
        verdicts=verdicts,
        requirements_from=requirements.source,
        **facts,
    )


# --- Tailored CVs


@dataclass(frozen=True)
class RewriteInput:
    content: str
    words: dict[int, str]
    language: Language
    requirements: list[dict[str, Any]]


def rewrite_input(build: CvBuild) -> RewriteInput:
    """In a tenant context: what the writer is sent for a build, with what checking its answer
    needs. One definition, so that the AI usage page can show again exactly what was sent."""
    analysis = PostingAnalysis.objects.filter(application_id=build.application_id).first()
    extraction = (analysis.extraction if analysis else None) or {}
    requirements = list(extraction.get("requirements", []))
    words = building.role_words(build)
    sources_by_role: dict[int, list[Source]] = {}
    for line in build.lines.order_by("position", "id"):
        sources_by_role.setdefault(line.role_id, []).extend(
            rewriting.source_of(line, words.get(line.role_id, ""))
        )
    language = building.language_of(build)
    content = rewriting.model_input(
        language, requirements, build.roles, sources_by_role, OwnWords.of(build.header)
    )
    return RewriteInput(content, words, language, requirements)


@shared_task(name="cv.propose_rewrites", soft_time_limit=4 * 60, time_limit=5 * 60)
def propose_rewrites(user_id: int, build_id: int) -> None:
    with tenant_context(user_id):
        build = CvBuild.objects.filter(pk=build_id, status=BuildStatus.DRAFTING).first()
        if build is None:
            return
        given = rewrite_input(build)
        content, words, language, requirements = (
            given.content,
            given.words,
            given.language,
            given.requirements,
        )
        vocabulary = building.vocabulary(build)

    # The call happens outside any tenant context, which is an open transaction.
    result: TaskResult[Rewrite] = run_task(
        user_id=user_id,
        task=rewriting.REWRITE,
        entity=("cv_build", build_id),
        content=content,
        origin=Origin.ASKED,
    )

    with tenant_context(user_id):
        build = CvBuild.objects.filter(pk=build_id, status=BuildStatus.DRAFTING).first()
        if build is None:
            return
        lines = list(build.lines.all())
        picked: list[str] = []
        if result.outcome == CallOutcome.OK and result.output is not None:
            lines, absorbed = rewriting.apply(
                result.output,
                lines,
                words,
                language=language,
                vocabulary=vocabulary,
                requirement_ids={requirement["id"] for requirement in requirements},
            )
            for line in absorbed:
                line.delete()
            for line in lines:
                line.save()
            building.propose_summary(
                build,
                [
                    SummarySentence.proposed(sentence)
                    for sentence in result.output.summary
                    if sentence.text.strip()
                ],
                lines,
                vocabulary,
            )
            picked = rewriting.picked_skills(
                result.output.skills, list(building.tagged_on(lines).values())
            )
            build.rewrite_outcome = ""
        else:
            # Nothing is lost: every line stays, in the person's own words, and so does the
            # summary (rule 8).
            build.rewrite_outcome = str(result.outcome)[:32]
        # Without a pick from the writer, code ranks the skills itself.
        build.skills = picked or building.ranked_skills(build, lines, requirements)
        build.status = BuildStatus.REVIEW
        build.save()


@shared_task(name="cv.render_build")
def render_build(user_id: int, build_id: int) -> None:
    with tenant_context(user_id):
        build = CvBuild.objects.filter(pk=build_id, status=BuildStatus.RENDERING).first()
        if build is None:
            return
        cv = building.document_of(build, list(build.lines.all()))

    # The layout is the slow part, and needs no database.
    rendered = None
    try:
        rendered = building.lay_out(cv)
        problems = building.problems_of(cv, rendered)
    except RenderError:
        problems = ["renderer_unavailable"]

    with tenant_context(user_id):
        build = (
            CvBuild.objects.filter(pk=build_id, status=BuildStatus.RENDERING)
            .select_related("application")
            .first()
        )
        if build is None:
            return
        if problems or rendered is None:
            build.status = BuildStatus.REVIEW
            build.render_problems = problems
            build.save()
            return
        build.document = building.file_pdf(build, rendered, timezone.localdate())
        build.status = BuildStatus.FINAL
        build.pages = rendered.pages
        build.dropped = building.dropped_lines(rendered)
        build.render_problems = []
        build.finalised_at = timezone.now()
        build.save()


# --- Cover letters


def bank_skills() -> list[str]:
    """In a tenant context: every skill named on a bullet of the bank, once each."""
    named = {
        skill.casefold(): skill
        for skills in ExperienceBullet.objects.values_list("skills", flat=True)
        for skill in skills
    }
    return sorted(named.values(), key=str.casefold)


@shared_task(name="cv.draft_letter", soft_time_limit=4 * 60, time_limit=5 * 60)
def draft_letter(user_id: int, letter_id: int) -> None:
    with tenant_context(user_id):
        letter = CoverLetter.objects.filter(pk=letter_id, status=BuildStatus.DRAFTING).first()
        if letter is None:
            return
        language: Language = "fr-CA" if letter.language == "fr-CA" else "en-CA"
        content = letters.model_input(letter, language)
        skills = bank_skills()

    result: TaskResult[Letter] = run_task(
        user_id=user_id,
        task=letters.LETTER,
        entity=("cover_letter", letter_id),
        content=content,
        origin=Origin.ASKED,
    )

    with tenant_context(user_id):
        letter = CoverLetter.objects.filter(pk=letter_id, status=BuildStatus.DRAFTING).first()
        if letter is None:
            return
        if result.outcome == CallOutcome.OK and result.output is not None:
            letter.body = "\n\n".join(
                " ".join(paragraph.text.split())
                for paragraph in result.output.paragraphs
                if paragraph.text.strip()
            )[:6000]
            letter.flags = letters.flags_for_draft(result.output, letter, language, skills)
            letter.outcome = ""
        else:
            # Nothing is lost: the person writes the letter, and it is checked the same way.
            letter.outcome = str(result.outcome)[:32]
        letter.status = BuildStatus.REVIEW
        letter.save()


@shared_task(name="cv.render_letter")
def render_letter(user_id: int, letter_id: int) -> None:
    today = timezone.localdate()
    with tenant_context(user_id):
        letter = (
            CoverLetter.objects.filter(pk=letter_id, status=BuildStatus.RENDERING)
            .select_related("application")
            .first()
        )
        if letter is None:
            return

    try:
        printed = letters.print_letter(letter, today, building.make_renderer(), building.read_back)
        problems = printed.problems
    except RenderError:
        printed, problems = None, ["renderer_unavailable"]

    with tenant_context(user_id):
        letter = (
            CoverLetter.objects.filter(pk=letter_id, status=BuildStatus.RENDERING)
            .select_related("application")
            .first()
        )
        if letter is None:
            return
        if problems or printed is None:
            letter.status = BuildStatus.REVIEW
            letter.render_problems = problems
            letter.save()
            return
        letter.document = letters.file_pdf(letter, printed, today)
        letter.status = BuildStatus.FINAL
        letter.pages = printed.pages
        letter.render_problems = []
        letter.finalised_at = timezone.now()
        letter.save()


# --- An application form's questions (ADRs 0061 to 0063)


def _finish_form(user_id: int, form_id: int, job: FormJob, **fields: Any) -> None:
    with tenant_context(user_id):
        # Only while that job is still the form's: one handed back as stalled is left alone.
        ApplicationForm.objects.filter(pk=form_id, job=job).update(
            job=FormJob.IDLE, updated_at=timezone.now(), **fields
        )


@shared_task(name="cv.read_form", soft_time_limit=4 * 60, time_limit=5 * 60)
def read_form(user_id: int, form_id: int) -> None:
    with tenant_context(user_id):
        form = ApplicationForm.objects.filter(pk=form_id, job=FormJob.READING).first()
        if form is None:
            return
        content = questions.model_input(form.paste)

    # The call happens outside any tenant context, which is an open transaction.
    result: TaskResult[ReadForm] = run_task(
        user_id=user_id,
        task=questions.READ_FORM,
        entity=("application_form", form_id),
        content=content,
        origin=Origin.ASKED,
    )

    if result.outcome != CallOutcome.OK or result.output is None:
        # The paste stays; the person adds the questions by hand (rule 8).
        _finish_form(user_id, form_id, FormJob.READING, outcome=str(result.outcome)[:32])
        return
    with tenant_context(user_id):
        form = ApplicationForm.objects.filter(pk=form_id, job=FormJob.READING).first()
        if form is None:
            return
        found, dropped = questions.verify(result.output, form.paste)
        added = questions.add_found(form, found)
        answering.fill_all(form, added)
    outcome = "" if found or dropped else "no_questions"
    _finish_form(user_id, form_id, FormJob.READING, outcome=outcome, dropped=dropped)


@shared_task(name="cv.draft_answers", soft_time_limit=4 * 60, time_limit=5 * 60)
def draft_answers(user_id: int, form_id: int) -> None:
    with tenant_context(user_id):
        form = ApplicationForm.objects.filter(pk=form_id, job=FormJob.DRAFTING).first()
        if form is None:
            return
        by_id = {question.pk: question for question in form.questions.filter(pk__in=form.draft_ids)}
        asked = [by_id[i] for i in form.draft_ids if i in by_id]
        if not asked:
            _finish_form(user_id, form_id, FormJob.DRAFTING, outcome="")
            return
        content = answering.model_input(form, asked)
        skills = bank_skills()

    result: TaskResult[FormAnswers] = run_task(
        user_id=user_id,
        task=answering.DRAFT,
        entity=("application_form", form_id),
        content=content,
        origin=Origin.ASKED,
    )

    if result.outcome != CallOutcome.OK or result.output is None:
        # Facts and kept answers are already filled; the rest stays for the person (rule 8).
        _finish_form(user_id, form_id, FormJob.DRAFTING, outcome=str(result.outcome)[:32])
        return
    with tenant_context(user_id):
        form = ApplicationForm.objects.filter(pk=form_id, job=FormJob.DRAFTING).first()
        if form is None:
            return
        asked = list(form.questions.filter(pk__in=form.draft_ids))
        answering.apply_draft(form, asked, result.output, skills)
    _finish_form(user_id, form_id, FormJob.DRAFTING, outcome="")
