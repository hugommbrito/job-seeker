"""What a call sent, made again from where it came from, and checked against what was sent.

`llm_calls` keeps no prompt, on purpose: what is sent holds a person's emails, CV and the
postings they read, and copying it into every call would keep it twice, in every backup. Each
call keeps instead the hash of its prompt, its content and the shape of answer asked for. Here
the prompt is built again by the same functions the call used, from the posting, message or
build it was about, and hashed the same way: an equal hash proves the text shown is exactly the
text that was sent. When the source or the prompt changed since, the text shown is what would
be sent today, and the page says so.

Called in the person's tenant context: everything read here is theirs, or shared.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

from apps.llm.gateway import WebSearch
from apps.llm.models import LlmCall
from apps.llm.service import ModelTask, input_hash

if TYPE_CHECKING:
    from apps.postings.models import JobPosting
    from apps.profiles.models import Track

Status = Literal["identical", "changed", "gone", "not_rebuildable"]


@dataclass(frozen=True)
class Rebuilt:
    status: Status
    system: str = ""
    content: str = ""
    # The kind of answer the call asked for, by the name of its schema.
    output: str = ""
    note: str = ""


# A builder returns the task as it is asked today and the content, or None when the posting,
# message or build the call was about no longer exists.
Builder = Callable[[int], tuple[ModelTask, str] | None]


def _job_posting(entity_id: int) -> tuple[ModelTask, str] | None:
    from apps.postings.models import JobPosting
    from apps.ranking import extraction

    posting = JobPosting.objects.filter(pk=entity_id).first()
    if posting is None:
        return None
    return extraction.POSTING_EXTRACTION, extraction.model_input(posting)


def _capture(entity_id: int) -> tuple[ModelTask, str] | None:
    from apps.postings.extraction import CAPTURE_EXTRACTION, model_input
    from apps.postings.models import UserPosting

    capture = UserPosting.objects.filter(pk=entity_id).first()
    if capture is None:
        return None
    return CAPTURE_EXTRACTION, model_input(capture.description_text, capture.url)


def _application(entity_id: int) -> tuple[ModelTask, str] | None:
    from apps.applications.models import Application
    from apps.cv.analysis import posting_of
    from apps.ranking import extraction

    application = Application.objects.filter(pk=entity_id).first()
    if application is None:
        return None
    return extraction.POSTING_EXTRACTION, extraction.model_input(posting_of(application))


def _judging(
    posting: JobPosting, extraction: dict[str, Any] | None, track: Track | None
) -> tuple[ModelTask, str] | None:
    from apps.ranking import judging
    from apps.ranking.evidence import evidence_for

    if extraction is None or track is None:
        return None
    task = ModelTask(
        name="fit-judge",
        prompt_version=judging.PROMPT_VERSION,
        system=judging.rubric_with(evidence_for(track), track.name),
        output=judging.FitVerdict,
    )
    return task, judging.judge_input(posting, extraction)


def _posting_score(entity_id: int) -> tuple[ModelTask, str] | None:
    from apps.ranking import extraction
    from apps.ranking.models import PostingScore

    score = PostingScore.objects.select_related("posting", "track").filter(pk=entity_id).first()
    if score is None:
        return None
    stored = extraction.stored(score.posting)
    return _judging(score.posting, stored.data if stored else None, score.track)


def _posting_analysis(entity_id: int) -> tuple[ModelTask, str] | None:
    from apps.cv.analysis import posting_of
    from apps.cv.models import PostingAnalysis

    analysis = (
        PostingAnalysis.objects.select_related("application", "track").filter(pk=entity_id).first()
    )
    if analysis is None:
        return None
    return _judging(posting_of(analysis.application), analysis.extraction, analysis.track)


def _mail_message(entity_id: int) -> tuple[ModelTask, str] | None:
    from apps.mail.models import MailMessage
    from apps.mail.reading import MAIL_CLASSIFICATION, model_input

    message = MailMessage.objects.filter(pk=entity_id).first()
    if message is None:
        return None
    return MAIL_CLASSIFICATION, model_input(message)


def _experience_import(entity_id: int) -> tuple[ModelTask, str] | None:
    from apps.experience.importing import BANK_IMPORT, model_input
    from apps.experience.models import ExperienceImport

    record = ExperienceImport.objects.filter(pk=entity_id).first()
    if record is None or not record.text:
        return None
    return BANK_IMPORT, model_input(record.text, record.kind)


def _cv_build(entity_id: int) -> tuple[ModelTask, str] | None:
    from apps.cv import rewriting
    from apps.cv.models import CvBuild
    from apps.cv.tasks import rewrite_input

    build = CvBuild.objects.filter(pk=entity_id).first()
    if build is None:
        return None
    return rewriting.REWRITE, rewrite_input(build).content


def _cover_letter(entity_id: int) -> tuple[ModelTask, str] | None:
    from apps.cv import letters
    from apps.cv.document import Language
    from apps.cv.models import CoverLetter

    letter = CoverLetter.objects.filter(pk=entity_id).first()
    if letter is None:
        return None
    language: Language = "fr-CA" if letter.language == "fr-CA" else "en-CA"
    return letters.LETTER, letters.model_input(letter, language)


def _form_reading(entity_id: int) -> tuple[ModelTask, str] | None:
    from apps.cv import questions
    from apps.cv.models import ApplicationForm

    form = ApplicationForm.objects.filter(pk=entity_id).first()
    if form is None or not form.paste:
        return None
    return questions.READ_FORM, questions.model_input(form.paste)


def _form_answers(entity_id: int) -> tuple[ModelTask, str] | None:
    from apps.cv import answering
    from apps.cv.models import ApplicationForm

    form = ApplicationForm.objects.filter(pk=entity_id).first()
    if form is None:
        return None
    by_id = {question.pk: question for question in form.questions.filter(pk__in=form.draft_ids)}
    asked = [by_id[i] for i in form.draft_ids if i in by_id]
    if not asked:
        return None
    return answering.DRAFT, answering.model_input(form, asked)


def _office_lookup(entity_id: int) -> tuple[ModelTask, str] | None:
    from apps.companies.models import OfficeLookup
    from apps.geo import web_lookup

    lookup = OfficeLookup.objects.filter(pk=entity_id).select_related("company").first()
    if lookup is None:
        return None
    content = web_lookup.model_input(lookup.company.name, lookup.domain, lookup.city)
    return web_lookup.OFFICE_FINDER, content


def web_search_of(call: LlmCall) -> WebSearch | None:
    """The search a call carried, so that a trial of it on another model carries it too. Only
    the office lookup has one (ADR 0057); without it, a model asked for that task's answer would
    have nothing to cite and could only make citations up."""
    from apps.companies.models import OfficeLookup
    from apps.geo import web_lookup

    if (call.task, call.entity_type) != ("office-finder", "office_lookup"):
        return None
    domain = OfficeLookup.objects.filter(pk=call.entity_id).values_list("domain", flat=True).first()
    return web_lookup.web_search_for(domain) if domain else None


BUILDERS: dict[tuple[str, str], Builder] = {
    ("extractor", "job_posting"): _job_posting,
    ("extractor", "user_posting"): _capture,
    ("extractor", "application"): _application,
    ("fit-judge", "posting_score"): _posting_score,
    ("fit-judge", "posting_analysis"): _posting_analysis,
    ("email-classifier", "mail_message"): _mail_message,
    ("bank-import", "experience_import"): _experience_import,
    ("writer", "cv_build"): _cv_build,
    ("writer", "cover_letter"): _cover_letter,
    ("extractor", "application_form"): _form_reading,
    ("writer", "application_form"): _form_answers,
    ("office-finder", "office_lookup"): _office_lookup,
}

# Calls that are not one source's prompt, and why.
NOT_REBUILDABLE = {
    "company-tagger": "A call about up to twenty companies at once, chosen by what was waiting "
    "at that hour: which ones cannot be told afterwards. Its answer is below.",
    "embedder": "Not a prompt: postings and tracks sent to be turned into vectors.",
}


def task_and_content(call: LlmCall) -> tuple[ModelTask, str] | None:
    """In the person's tenant context: the call's task and content as they would be sent today,
    or None when it cannot be built again. What a trial on another model sends."""
    if call.task in NOT_REBUILDABLE:
        return None
    builder = BUILDERS.get((call.task, call.entity_type))
    return builder(call.entity_id) if builder is not None else None


def rebuild(call: LlmCall) -> Rebuilt:
    """In the person's tenant context: what this call sent, as exactly as it can be known."""
    if call.task in NOT_REBUILDABLE:
        return Rebuilt("not_rebuildable", note=NOT_REBUILDABLE[call.task])
    builder = BUILDERS.get((call.task, call.entity_type))
    if builder is None:
        return Rebuilt("not_rebuildable", note="This kind of call cannot be shown again.")
    built = builder(call.entity_id)
    if built is None:
        return Rebuilt(
            "gone",
            note="What this call was about has been deleted since, so what was sent cannot be "
            "shown again.",
        )
    task, content = built
    shown = Rebuilt("identical", system=task.system, content=content, output=task.output.__name__)
    if input_hash(task, content) == call.input_hash:
        return shown
    if task.prompt_version != call.prompt_version:
        note = (
            f"The instructions have changed since (version {call.prompt_version} then, "
            f"{task.prompt_version} now). This is what would be sent today."
        )
    else:
        note = (
            "What this call was about changed since (the posting, the message, your experience "
            "or the build), so this is what would be sent today, not exactly what was sent."
        )
    return Rebuilt("changed", shown.system, shown.content, shown.output, note)
