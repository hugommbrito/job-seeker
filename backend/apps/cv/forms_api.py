"""An application form's questions and answers, and the facts code answers them from.

``router`` is mounted under ``/applications``: a form belongs to one application, and another
person's application is simply not found (row-level security). ``facts_router`` holds the
person's application facts, under ``/cv``. Reads are open to the demo account; anything that
writes or asks the model is denied to it.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from django.db import transaction
from django.http import HttpRequest
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja import Router, Schema, Status
from ninja.errors import HttpError
from pydantic import Field, StringConstraints

from apps.accounts.demo import demo_denied, demo_readable
from apps.applications.models import Application
from apps.cv import answering, facts, questions
from apps.cv.api import MAX_ANSWERS, AnswerOut
from apps.cv.facts import Facts
from apps.cv.models import (
    DRAFTED_TOPICS,
    Answer,
    AnswerFrom,
    AnswerKind,
    ApplicationForm,
    FieldType,
    FormJob,
    FormQuestion,
    QuestionOrigin,
    Topic,
)
from apps.cv.tasks import STALLED_AFTER, bank_skills, draft_answers, read_form
from apps.tenancy.context import current_user_id

router = Router(tags=["application help"])
facts_router = Router(tags=["application help"])


class FormSourceOut(Schema):
    id: int
    text: str
    evidence_level: str


class FormFlagOut(Schema):
    sentence: str
    problems: list[str]


class SimilarAnswerOut(Schema):
    id: int
    question: str
    text: str
    language: str


class FormQuestionOut(Schema):
    id: int
    position: int
    # The employer's words. Untrusted: shown as text.
    label: str
    hint: str
    field_type: FieldType
    options: list[str]
    required: bool
    max_chars: int | None
    topic: Topic
    # The person chose the topic; code no longer sorts the question again.
    topic_chosen: bool
    origin: QuestionOrigin
    answer: str
    # "fact", "saved", "writer", "person", or "" when there is no answer.
    answer_from: str
    note: str
    # The bullets a drafted answer rests on, as the form froze them.
    cited: list[FormSourceOut]
    flags: list[FormFlagOut]
    problems: list[str]
    used_at: datetime | None
    # The writer drafts it; the others are answered by code or by the person alone.
    drafted: bool
    # The person's kept answers to questions close to this one.
    similar: list[SimilarAnswerOut]


class ApplicationFormOut(Schema):
    # False until the first question or paste: nothing is stored for the application yet.
    exists: bool
    language: str
    # "reading", "drafting", or "" when the worker is doing nothing for it.
    job: str
    # Why the last job produced nothing: an outcome of apps.llm, "stalled" or "no_questions".
    outcome: str
    # Questions the model read that the paste does not hold word for word: not added.
    dropped: list[str]
    has_paste: bool
    updated_at: datetime | None
    questions: list[FormQuestionOut]


def _application(application_id: int) -> Application:
    return get_object_or_404(Application, pk=application_id)


def _form(application: Application) -> ApplicationForm | None:
    """The application's form, after handing back a job whose worker never answered."""
    form = ApplicationForm.objects.filter(application=application).first()
    if form is not None and form.job and timezone.now() - form.updated_at > STALLED_AFTER:
        form.job = FormJob.IDLE
        form.outcome = "stalled"
        form.save(update_fields=["job", "outcome", "updated_at"])
    return form


def _open(application: Application) -> ApplicationForm:
    """The application's form, made the first time with what its answers may rest on."""
    form = _form(application)
    if form is None:
        form = ApplicationForm(
            application=application, language=answering.first_language(application)
        )
        answering.refresh(form)
        form.save()
    return form


def _existing(application_id: int) -> ApplicationForm:
    """The application's form, which a question of it implies: never made here."""
    form = _form(_application(application_id))
    if form is None:
        raise HttpError(404, "Not Found")
    return form


def _idle(form: ApplicationForm) -> None:
    if form.job == FormJob.READING:
        raise HttpError(409, "The paste is still being read.")
    if form.job == FormJob.DRAFTING:
        raise HttpError(409, "The answers are still being drafted.")


def _question_out(
    question: FormQuestion, sources: dict[int, FormSourceOut], kept: list[facts.Kept]
) -> FormQuestionOut:
    near = [
        answer
        for answer in questions.similar(question.label, kept)
        if answer.text.strip() != question.answer.strip()
    ]
    return FormQuestionOut(
        id=question.pk,
        position=question.position,
        label=question.label,
        hint=question.hint,
        field_type=FieldType(question.field_type),
        options=list(question.options),
        required=question.required,
        max_chars=question.max_chars,
        topic=Topic(question.topic),
        topic_chosen=question.topic_chosen,
        origin=QuestionOrigin(question.origin),
        answer=question.answer,
        answer_from=question.answer_from,
        note=question.note,
        cited=[sources[i] for i in question.cited if i in sources],
        flags=[FormFlagOut(**flag) for flag in question.flags],
        problems=list(question.problems),
        used_at=question.used_at,
        drafted=question.topic in DRAFTED_TOPICS,
        similar=[
            SimilarAnswerOut(
                id=answer.id, question=answer.question, text=answer.text, language=answer.language
            )
            for answer in near
        ],
    )


def _out(application: Application, form: ApplicationForm | None) -> ApplicationFormOut:
    if form is None:
        return ApplicationFormOut(
            exists=False,
            language=answering.first_language(application),
            job="",
            outcome="",
            dropped=[],
            has_paste=False,
            updated_at=None,
            questions=[],
        )
    sources = {
        entry["id"]: FormSourceOut(
            id=entry["id"], text=entry["text"], evidence_level=entry["evidence_level"]
        )
        for entry in form.sources
    }
    kept = questions.kept_answers()
    return ApplicationFormOut(
        exists=True,
        language=form.language,
        job=form.job,
        outcome=form.outcome,
        dropped=[label for label in form.dropped if not questions.is_on_form(form, label)],
        has_paste=bool(form.paste),
        updated_at=form.updated_at,
        questions=[
            _question_out(question, sources, kept)
            for question in form.questions.order_by("position", "id")
        ],
    )


@router.get("/{int:application_id}/form", response=ApplicationFormOut)
@demo_readable
def get_form(request: HttpRequest, application_id: int) -> ApplicationFormOut:
    application = _application(application_id)
    return _out(application, _form(application))


class PasteIn(Schema):
    text: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=questions.MAX_PASTE)
    ]


@router.post("/{int:application_id}/form/paste", response={202: ApplicationFormOut})
@demo_denied
def paste_form(
    request: HttpRequest, application_id: int, payload: PasteIn
) -> Status[ApplicationFormOut]:
    """Read the questions out of the form's text the person pasted, in the background."""
    application = _application(application_id)
    form = _open(application)
    _idle(form)
    if form.questions.count() >= questions.MAX_QUESTIONS:
        raise HttpError(409, f"A form holds at most {questions.MAX_QUESTIONS} questions.")
    form.paste = payload.text
    form.job = FormJob.READING
    form.outcome = ""
    form.dropped = []
    form.save()
    user_id, form_id = current_user_id(), form.pk
    # After commit, so the worker sees the row; robust, so a broker that is down costs this
    # reading (it can be asked for again once it is handed back), not the request.
    transaction.on_commit(lambda: read_form.delay(user_id, form_id), robust=True)
    return Status(202, _out(application, form))


Label = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=questions.MAX_LABEL)
]
Hint = Annotated[str, StringConstraints(strip_whitespace=True, max_length=questions.MAX_HINT)]
Option = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=questions.MAX_OPTION)
]
Options = Annotated[list[Option], Field(max_length=questions.MAX_OPTIONS)]
Limit = Annotated[int, Field(ge=1, le=100_000)]
AnswerText = Annotated[
    str, StringConstraints(strip_whitespace=True, max_length=answering.MAX_ANSWER)
]


class QuestionIn(Schema):
    label: Label
    hint: Hint = ""
    field_type: FieldType = FieldType.TEXT
    options: Options = Field(default_factory=list)
    required: bool = False
    max_chars: Limit | None = None
    # By default code sorts the question from its words.
    topic: Topic | None = None


@router.post("/{int:application_id}/form/questions", response={201: ApplicationFormOut})
@demo_denied
def add_question(
    request: HttpRequest, application_id: int, payload: QuestionIn
) -> Status[ApplicationFormOut]:
    """Add a question by hand, with code's answer to it when it has one."""
    application = _application(application_id)
    form = _open(application)
    if form.questions.count() >= questions.MAX_QUESTIONS:
        raise HttpError(409, f"A form holds at most {questions.MAX_QUESTIONS} questions.")
    if questions.is_on_form(form, payload.label):
        raise HttpError(409, "This question is already on the form.")
    question = questions.add(
        form,
        questions.NewQuestion(
            label=payload.label,
            hint=payload.hint,
            field_type=payload.field_type,
            options=list(dict.fromkeys(payload.options)),
            required=payload.required,
            max_chars=payload.max_chars,
            topic=payload.topic,
        ),
        QuestionOrigin.PERSON,
    )
    answering.fill_all(form, [question])
    return Status(201, _out(application, form))


class QuestionPatch(Schema):
    label: Label | None = None
    hint: Hint | None = None
    field_type: FieldType | None = None
    options: Options | None = None
    required: bool | None = None
    # Null clears the limit; leaving it out keeps it.
    max_chars: Limit | None = None
    topic: Topic | None = None
    # The person's own answer; empty clears it.
    answer: AnswerText | None = None
    # Entered on the employer's form: frozen until unmarked.
    used: bool | None = None
    move: Literal["up", "down"] | None = None


def _recheck(form: ApplicationForm, question: FormQuestion, skills: list[str]) -> None:
    """Check the answer as it now stands: a draft against the bullets it cites, the person's
    edit against every bullet the form was given. A fact or a kept answer is the person's own
    words and is only held to the question's options and limit."""
    if not question.answer:
        question.flags, question.problems = [], []
    elif question.answer_from == AnswerFrom.WRITER:
        question.flags, question.problems = answering.check(
            form, question, question.answer, skills, question.cited
        )
    elif question.answer_from == AnswerFrom.PERSON:
        question.flags, question.problems = answering.check(form, question, question.answer, skills)
    else:
        question.flags = []
        question.problems = answering.problems_of(question, question.answer)


def _move(question: FormQuestion, direction: str) -> None:
    siblings = list(question.form.questions.order_by("position", "id"))
    index = next(i for i, other in enumerate(siblings) if other.pk == question.pk)
    other_index = index - 1 if direction == "up" else index + 1
    if not 0 <= other_index < len(siblings):
        return
    siblings[index], siblings[other_index] = siblings[other_index], siblings[index]
    for position, sibling in enumerate(siblings):
        if sibling.position != position:
            FormQuestion.objects.filter(pk=sibling.pk).update(position=position)
    question.position = other_index


@router.patch("/{int:application_id}/form/questions/{int:question_id}", response=ApplicationFormOut)
@demo_denied
def change_question(
    request: HttpRequest, application_id: int, question_id: int, payload: QuestionPatch
) -> ApplicationFormOut:
    """Correct a question, choose its topic, write or clear its answer, mark it as entered."""
    application = _application(application_id)
    form = _existing(application_id)
    question = get_object_or_404(FormQuestion, pk=question_id, form=form)
    given = payload.model_fields_set
    unmarking = payload.used is False
    if question.used_at is not None and not unmarking and given - {"used", "move"}:
        raise HttpError(409, "This answer is marked as entered on the form: unmark it first.")
    if "answer" in given and form.job == FormJob.DRAFTING and question.pk in form.draft_ids:
        raise HttpError(409, "This answer is being drafted: wait for the draft.")
    topic = payload.topic or question.topic
    if payload.answer and topic == Topic.DEMOGRAPHIC:
        raise HttpError(409, "This app does not keep answers to self-identification questions.")
    renamed = bool(payload.label) and payload.label != question.label
    if renamed and questions.is_on_form(form, payload.label or ""):
        raise HttpError(409, "This question is already on the form.")

    before = question.topic
    for name in ("label", "hint", "field_type", "options", "required"):
        value = getattr(payload, name)
        if name in given and value is not None:
            setattr(question, name, list(dict.fromkeys(value)) if name == "options" else value)
    if "max_chars" in given:
        question.max_chars = payload.max_chars
    if payload.topic is not None:
        question.topic, question.topic_chosen = payload.topic, True
    elif not question.topic_chosen and given & {"label", "hint", "field_type"}:
        question.topic = questions.topic_of(question.label, question.hint, question.field_type)
    if payload.used is not None:
        question.used_at = timezone.now() if payload.used else None

    skills = bank_skills()
    # A question reworded may ask for another fact (another currency, another country).
    reworded = bool(given & {"label", "hint", "field_type", "options"})
    by_code = question.answer_from in (AnswerFrom.NONE, AnswerFrom.FACT, AnswerFrom.SAVED)
    if question.topic != before or (reworded and by_code):
        # Another topic, another way to answer: code fills it again, unless the person wrote it
        # or the writer's draft still fits. Self-identification is cleared whoever wrote it.
        still_drafted = question.topic in DRAFTED_TOPICS and (
            before in DRAFTED_TOPICS or question.topic == before
        )
        keep_draft = question.answer_from == AnswerFrom.WRITER and still_drafted
        if question.topic == Topic.DEMOGRAPHIC or not (answering.frozen(question) or keep_draft):
            answering.clear(question)
            answering.fill_all(form, [question])
    if "answer" in given and payload.answer is not None and payload.answer != question.answer:
        question.answer = payload.answer
        question.answer_from = AnswerFrom.PERSON if payload.answer else AnswerFrom.NONE
        question.note, question.cited = "", []
    _recheck(form, question, skills)
    question.save()
    if payload.move is not None:
        _move(question, payload.move)
    return _out(application, form)


@router.delete("/{int:application_id}/form/questions/{int:question_id}", response={204: None})
@demo_denied
def delete_question(request: HttpRequest, application_id: int, question_id: int) -> Status[None]:
    form = _existing(application_id)
    get_object_or_404(FormQuestion, pk=question_id, form=form).delete()
    return Status(204, None)


class DraftIn(Schema):
    language: Literal["en", "fr"] | None = None
    # What the person wants of the draft ("shorter", "mention the migration"). Their own words.
    note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)] = ""
    # Only these questions, drafted again even if the person wrote them. By default every
    # question that is not entered and that the person did not write.
    question_ids: list[int] | None = None


@router.post("/{int:application_id}/form/draft", response={202: ApplicationFormOut})
@demo_denied
def draft(
    request: HttpRequest, application_id: int, payload: DraftIn
) -> Status[ApplicationFormOut]:
    """Fill what code can at once, and ask the writer for the rest in the background."""
    application = _application(application_id)
    form = _form(application)
    if form is None or not form.questions.exists():
        raise HttpError(409, "Add the form's questions first.")
    _idle(form)
    if payload.language is not None:
        form.language = payload.language
    answering.refresh(form, payload.note)
    asked = form.questions.filter(used_at__isnull=True).order_by("position", "id")
    explicit = payload.question_ids is not None
    if explicit:
        asked = asked.filter(pk__in=payload.question_ids or [])
    targets = list(asked)
    if explicit:
        # Asked for by name: the person's own answer is drafted again too.
        for question in targets:
            if question.answer_from == AnswerFrom.PERSON:
                question.answer_from = AnswerFrom.NONE
    left = answering.fill_all(
        form, targets, answering.frozen_answers(form), reuse_kept=not explicit
    )
    form.outcome = ""
    form.draft_ids = [question.pk for question in left]
    if left:
        form.job = FormJob.DRAFTING
        user_id, form_id = current_user_id(), form.pk
        transaction.on_commit(lambda: draft_answers.delay(user_id, form_id), robust=True)
    form.save()
    return Status(202, _out(application, form))


class KeepIn(Schema):
    # That the person read every flagged sentence and stands by it as written.
    acknowledged: bool = False


_KIND = {
    Topic.SALARY: AnswerKind.SALARY,
    Topic.START_DATE: AnswerKind.AVAILABILITY,
    Topic.WORK_AUTHORISATION: AnswerKind.AUTHORISATION,
    Topic.SPONSORSHIP: AnswerKind.AUTHORISATION,
    Topic.MOTIVATION: AnswerKind.WHY_US,
}


@router.post(
    "/{int:application_id}/form/questions/{int:question_id}/keep", response={201: AnswerOut}
)
@demo_denied
def keep_answer(
    request: HttpRequest, application_id: int, question_id: int, payload: KeepIn
) -> Status[Answer]:
    """Keep this answer with the person's other answers, to reuse on later forms."""
    form = _existing(application_id)
    question = get_object_or_404(FormQuestion, pk=question_id, form=form)
    if question.topic == Topic.DEMOGRAPHIC:
        raise HttpError(409, "This app does not keep answers to self-identification questions.")
    if not question.answer.strip():
        raise HttpError(409, "There is no answer to keep.")
    if (question.flags or question.problems) and not payload.acknowledged:
        raise HttpError(409, "Read each flagged sentence first, and say you stand by it.")
    asked = question.label[:300]
    answer = Answer.objects.filter(question=asked, language=form.language).first()
    if answer is None:
        if Answer.objects.count() >= MAX_ANSWERS:
            raise HttpError(409, f"Keep at most {MAX_ANSWERS} answers.")
        answer = Answer(question=asked, language=form.language)
    answer.kind = _KIND.get(Topic(question.topic), AnswerKind.OTHER)
    answer.text = question.answer[:4000]
    answer.save()
    return Status(201, answer)


# --- The person's application facts


@facts_router.get("/facts", response=Facts)
@demo_readable
def get_facts(request: HttpRequest) -> Facts:
    return facts.load()


@facts_router.put("/facts", response=Facts)
@demo_denied
def put_facts(request: HttpRequest, payload: Facts) -> Facts:
    return facts.save(payload)
