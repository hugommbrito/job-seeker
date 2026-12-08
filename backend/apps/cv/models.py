"""What application help keeps per person: the analysis of a posting they are applying to.

An analysis belongs to an application and reads the application's own frozen copy of the
posting, so it works the same for a posting saved from the feed, one captured by hand and one
typed in. It stores what the model proposed after code checked it: the posting's requirements
with their quotes, and a verdict on each against the person's bank. Coverage, gaps and keywords
are worked out from those when they are read, never stored, so a change to the bank shows at
once.
"""

from __future__ import annotations

from typing import ClassVar

from django.db import models

from apps.applications.models import Application
from apps.profiles.models import Track
from apps.tenancy.models import TenantModel


class AnalysisStatus(models.TextChoices):
    PENDING = "pending", "Being read"
    READY = "ready", "Ready"
    # The model was not asked, failed or refused, or the posting has no text. Nothing is lost:
    # the application is as it was, and the analysis can be asked for again.
    NOT_EVALUATED = "not_evaluated", "Not evaluated"


class RequirementsFrom(models.TextChoices):
    # The shared reading the ranking made of the same text: no call was needed.
    CATALOG = "catalog", "The feed's reading"
    APPLICATION = "application", "Read for this application"


class PostingAnalysis(TenantModel):
    application = models.OneToOneField(
        Application, on_delete=models.CASCADE, related_name="analysis"
    )
    # The track whose evidence the requirements were judged against.
    track = models.ForeignKey(
        Track, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    status = models.CharField(
        max_length=16, choices=AnalysisStatus.choices, default=AnalysisStatus.PENDING
    )
    # Machine-readable: an outcome of apps.llm, "no_text", "no_tracks" or "stalled".
    error = models.CharField(max_length=32, blank=True, default="")
    # The title and text that were read, so a changed copy is read again.
    content_hash = models.CharField(max_length=64, blank=True, default="")
    # "en" or "fr": the language the posting is written in, which a tailored CV follows.
    language = models.CharField(max_length=8, blank=True, default="")
    requirements_from = models.CharField(
        max_length=12, choices=RequirementsFrom.choices, blank=True, default=""
    )
    # apps.ranking.extraction.Extracted after its checks, and apps.ranking.judging.check's
    # verdicts. Both say only what code let stand.
    extraction = models.JSONField(null=True, blank=True)
    verdicts = models.JSONField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=models.Q(status__in=AnalysisStatus.values),
                name="posting_analysis_status_valid",
            ),
        ]

    def __str__(self) -> str:
        return f"posting analysis {self.pk}"


class CvDetails(TenantModel):
    """What a person's CVs say about them besides their experience: name, contact, headline.

    One row per person, the JSON validated on every read by ``apps.cv.details.Details``. A build
    takes a copy, which the person may then adjust for that one CV.
    """

    data = models.JSONField(default=dict, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints: ClassVar = [
            models.UniqueConstraint(fields=["user"], name="cv_details_one_per_user"),
        ]

    def __str__(self) -> str:
        return f"cv details {self.pk}"


class Decision(models.TextChoices):
    PENDING = "pending", "Not decided"
    REWRITE = "rewrite", "Use the rewrite"
    ORIGINAL = "original", "Keep my words"
    DROP = "drop", "Leave out"


class BuildStatus(models.TextChoices):
    # The lines are chosen; the model is proposing rewrites.
    DRAFTING = "drafting", "Proposing rewrites"
    # Each line waits for the person to decide.
    REVIEW = "review", "Waiting for your review"
    RENDERING = "rendering", "Making the PDF"
    # The PDF is made, checked and on file with the application: the version sent.
    FINAL = "final", "On file"


class CvBuild(TenantModel):
    """One tailored CV for one application, from the bank's bullets to a checked PDF."""

    application = models.ForeignKey(Application, on_delete=models.CASCADE, related_name="cv_builds")
    track = models.ForeignKey(
        Track, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    language = models.CharField(max_length=5, default="en-CA")
    status = models.CharField(
        max_length=12, choices=BuildStatus.choices, default=BuildStatus.DRAFTING
    )
    # Why there are no proposals to review: an outcome of apps.llm, or "stalled". The lines are
    # still there, in the person's own words.
    rewrite_outcome = models.CharField(max_length=32, blank=True, default="")
    # apps.cv.details.Details, as this CV uses it.
    header = models.JSONField(default=dict, blank=True)
    # The roles as they were when the CV was started: [{id, kind, title, organisation,
    # location, started, ended, is_current}]. A later edit of the bank changes no build.
    roles = models.JSONField(default=list, blank=True)
    # The posting's tools, for ordering the skills line; never a source of claims.
    stack = models.JSONField(default=list, blank=True)
    # The summary the writer proposed for this CV, its sentences with the bullets each names
    # ([{text, source_ids}]), and what apps.cv.rewriting.check_summary found wrong with it.
    # Each with a default of the database's own, so that the version still running during a
    # deploy can insert a build without them.
    summary_proposed = models.TextField(blank=True, default="", db_default="")
    summary_sentences = models.JSONField(
        default=list, blank=True, db_default=models.Value([], models.JSONField())
    )
    summary_problems = models.JSONField(
        default=list, blank=True, db_default=models.Value([], models.JSONField())
    )
    # Whether the CV opens with the proposal, the person's own summary, or none. "original"
    # until there is a proposal to decide on, so that a build without one is never held up.
    summary_decision = models.CharField(
        max_length=10, choices=Decision.choices, default=Decision.ORIGINAL, db_default="original"
    )
    # The skills line in order: the writer's pick among the skills tagged on the build's
    # bullets, or code's when there is none, as the person then adjusted it. Only those tagged
    # on a bullet the CV shows are printed. Null on builds made before there was a pick: they
    # list every skill on their shown bullets, the posting's tools first.
    skills = models.JSONField(null=True, blank=True)
    # Why the last PDF could not be made or sent: apps.cv.pdf and apps.cv.canadian reasons.
    render_problems = models.JSONField(default=list, blank=True)
    # Lines left out to fit two pages, in the order they were dropped.
    dropped = models.JSONField(default=list, blank=True)
    pages = models.PositiveSmallIntegerField(null=True, blank=True)
    document = models.ForeignKey(
        "documents.Document", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    finalised_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=models.Q(status__in=BuildStatus.values), name="cv_build_status_valid"
            ),
            models.CheckConstraint(
                condition=models.Q(language__in=["en-CA", "fr-CA"]),
                name="cv_build_language_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(summary_decision__in=Decision.values),
                name="cv_build_summary_decision_valid",
            ),
            # As for a line: the writer's summary is never the one used while code found a
            # problem with it.
            models.CheckConstraint(
                condition=~models.Q(summary_decision="rewrite")
                | (models.Q(summary_problems=[]) & ~models.Q(summary_proposed="")),
                name="cv_build_summary_rewrite_only_when_sound",
            ),
        ]

    def __str__(self) -> str:
        return f"cv build {self.pk}"


class CvLine(TenantModel):
    """One line of a tailored CV: the bank bullets it comes from, and what may be said of them.

    ``sources`` freezes the bullets as they were, so the diff and the checks still hold after
    the bank changes. A rewrite stands only if ``apps.cv.claims`` found no problem with it.
    """

    build = models.ForeignKey(CvBuild, on_delete=models.CASCADE, related_name="lines")
    # The bank role the bullets belong to, by id: the build's ``roles`` holds the role itself.
    role_id = models.BigIntegerField()
    # [{id, text, evidence_level, skills, metrics}], in the bank's order.
    sources = models.JSONField(default=list)
    # The lowest level among the sources, computed in code.
    evidence_level = models.CharField(max_length=12)
    proposed = models.TextField(blank=True, default="")
    # apps.cv.claims problems with the proposal; a rewrite with any cannot be used.
    problems = models.JSONField(default=list, blank=True)
    # The posting's requirements the model said the line speaks to. Shown, never trusted.
    requirement_ids = models.JSONField(default=list, blank=True)
    decision = models.CharField(max_length=10, choices=Decision.choices, default=Decision.PENDING)
    # Lower is more important; on overflow the highest goes first (apps.cv.pdf.fit).
    priority = models.PositiveIntegerField(default=0)
    # Order within its role on the CV.
    position = models.PositiveIntegerField(default=0)

    class Meta:
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=models.Q(decision__in=Decision.values), name="cv_line_decision_valid"
            ),
            # The model's text can never be the one used while code found a problem with it.
            models.CheckConstraint(
                condition=~models.Q(decision="rewrite")
                | (models.Q(problems=[]) & ~models.Q(proposed="")),
                name="cv_line_rewrite_only_when_sound",
            ),
        ]

    def __str__(self) -> str:
        return f"cv line {self.pk}"


class AnswerKind(models.TextChoices):
    SALARY = "salary", "Salary expectation"
    WHY_US = "why_us", "Why this company"
    AVAILABILITY = "availability", "Availability"
    AUTHORISATION = "authorisation", "Work authorisation"
    OTHER = "other", "Other"


class Answer(TenantModel):
    """A reply the person reuses on application forms, in their own words.

    Typed by the person, or a form's answer they chose to keep (ADR 0063): a draft becomes one
    only when the person saves it. The bank of answers is what the person is prepared to say,
    like the experience bank. A cover letter and a form's drafts may quote from it.
    """

    kind = models.CharField(max_length=16, choices=AnswerKind.choices, default=AnswerKind.OTHER)
    # The question as forms ask it, for "other" especially.
    question = models.CharField(max_length=300, blank=True, default="")
    text = models.TextField()
    language = models.CharField(max_length=2, default="en")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=models.Q(kind__in=AnswerKind.values), name="answer_kind_valid"
            ),
            models.CheckConstraint(
                condition=models.Q(language__in=["en", "fr"]), name="answer_language_valid"
            ),
        ]

    def __str__(self) -> str:
        return f"answer {self.pk}"


class CoverLetter(TenantModel):
    """A cover letter for one application: drafted by the model, edited and filed by the person.

    The draft rests on bank bullets frozen in ``sources`` and on the person's own words in
    ``context`` (their details and answers, the company and the role). Every sentence that says
    more than those is flagged (``apps.cv.claims.check_prose``), again after each edit; a PDF
    is made only once the person has acknowledged what is still flagged.
    """

    application = models.ForeignKey(
        Application, on_delete=models.CASCADE, related_name="cover_letters"
    )
    language = models.CharField(max_length=5, default="en-CA")
    status = models.CharField(
        max_length=12, choices=BuildStatus.choices, default=BuildStatus.DRAFTING
    )
    # Why there is no draft: an outcome of apps.llm, or "stalled". The person writes it instead.
    outcome = models.CharField(max_length=32, blank=True, default="")
    # The bank bullets the draft may rest on: [{id, text, evidence_level, skills, metrics,
    # role_words}].
    sources = models.JSONField(default=list, blank=True)
    # Words the letter may use without a bullet behind them: {"company", "role", "answers",
    # "posting_stack"}.
    context = models.JSONField(default=dict, blank=True)
    # apps.cv.details.Details, as this letter uses it.
    header = models.JSONField(default=dict, blank=True)
    # The letter, the model's draft at first and the person's words once edited.
    body = models.TextField(blank=True, default="")
    # [{sentence, problems}] for the body as it stands.
    flags = models.JSONField(default=list, blank=True)
    render_problems = models.JSONField(default=list, blank=True)
    pages = models.PositiveSmallIntegerField(null=True, blank=True)
    document = models.ForeignKey(
        "documents.Document", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    finalised_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=models.Q(status__in=BuildStatus.values),
                name="cover_letter_status_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(language__in=["en-CA", "fr-CA"]),
                name="cover_letter_language_valid",
            ),
        ]

    def __str__(self) -> str:
        return f"cover letter {self.pk}"


# --- An application form's questions and their answers (ADRs 0061 to 0063)


class FieldType(models.TextChoices):
    TEXT = "text", "Short text"
    PARAGRAPH = "paragraph", "Paragraph"
    CHOICE = "choice", "Choice"
    YES_NO = "yes_no", "Yes or no"
    NUMBER = "number", "Number"
    FILE = "file", "File"


class Topic(models.TextChoices):
    """What a question asks about, which decides who answers it."""

    # Answered by code from the person's application facts (ADR 0062).
    SALARY = "salary", "Salary"
    WORK_AUTHORISATION = "work_authorisation", "Work authorisation"
    SPONSORSHIP = "sponsorship", "Sponsorship"
    LOCATION = "location", "Where you live"
    RELOCATION = "relocation", "Relocation"
    START_DATE = "start_date", "Start date"
    LINKS = "links", "Links"
    # Never drafted.
    PERSONAL = "personal", "Only you can answer"
    DEMOGRAPHIC = "demographic", "Voluntary self-identification"
    DOCUMENT = "document", "A file to upload"
    # Drafted by the writer from the person's bank (ADR 0063).
    MOTIVATION = "motivation", "Why this company"
    EXPERIENCE = "experience", "About your work"


FACT_TOPICS = frozenset(
    {
        Topic.SALARY,
        Topic.WORK_AUTHORISATION,
        Topic.SPONSORSHIP,
        Topic.LOCATION,
        Topic.RELOCATION,
        Topic.START_DATE,
        Topic.LINKS,
    }
)
DRAFTED_TOPICS = frozenset({Topic.MOTIVATION, Topic.EXPERIENCE})


class QuestionOrigin(models.TextChoices):
    PASTE = "paste", "Read from a paste"
    PERSON = "person", "Added by hand"


class AnswerFrom(models.TextChoices):
    NONE = "", "No answer"
    FACT = "fact", "Your application facts"
    SAVED = "saved", "Your saved answer"
    WRITER = "writer", "Drafted from your bullets"
    PERSON = "person", "Your words"


class FormJob(models.TextChoices):
    IDLE = "", "Idle"
    READING = "reading", "Reading a paste"
    DRAFTING = "drafting", "Drafting answers"


class ApplicationForm(TenantModel):
    """The questions one application's form asks, and what the person answers.

    The questions come from a paste or from the person (ADR 0061). ``sources`` and ``context``
    freeze what the answers may rest on when they are drafted: the bank bullets, and words that
    need no bullet (the company, the role, the posting, the person's own details, facts and kept
    answers).
    """

    application = models.OneToOneField(Application, on_delete=models.CASCADE, related_name="form")
    # "en" or "fr": the language answers are drafted and kept in.
    language = models.CharField(max_length=2, default="en")
    # What the worker is doing for this form, if anything: one job at a time.
    job = models.CharField(max_length=10, choices=FormJob.choices, blank=True, default="")
    # Why the last job produced nothing: an outcome of apps.llm, "stalled" or "no_questions".
    outcome = models.CharField(max_length=32, blank=True, default="")
    # The last text the person pasted, kept to show the call again and to read it again.
    # Untrusted: the employer's words.
    paste = models.TextField(blank=True, default="")
    # Questions the model read that the paste does not hold word for word: listed, not added.
    dropped = models.JSONField(default=list, blank=True)
    # [{id, text, evidence_level, skills, metrics, role_words}]: what drafts may rest on.
    sources = models.JSONField(default=list, blank=True)
    # {"company", "role", "requirements", "stack", "posting", "own", "note"}.
    context = models.JSONField(default=dict, blank=True)
    # The questions the last draft was asked for, in order: what that call was sent.
    draft_ids = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=models.Q(language__in=["en", "fr"]),
                name="application_form_language_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(job__in=FormJob.values), name="application_form_job_valid"
            ),
        ]

    def __str__(self) -> str:
        return f"application form {self.pk}"


class FormQuestion(TenantModel):
    """One question of an application form, and the answer the person will enter."""

    form = models.ForeignKey(ApplicationForm, on_delete=models.CASCADE, related_name="questions")
    position = models.PositiveIntegerField(default=0)
    # The employer's words, as the paste holds them or the person typed them. Untrusted.
    label = models.CharField(max_length=1000)
    hint = models.TextField(blank=True, default="")
    field_type = models.CharField(max_length=10, choices=FieldType.choices, default=FieldType.TEXT)
    options = models.JSONField(default=list, blank=True)
    required = models.BooleanField(default=False)
    max_chars = models.PositiveIntegerField(null=True, blank=True)
    topic = models.CharField(max_length=20, choices=Topic.choices, default=Topic.EXPERIENCE)
    # The person chose the topic: code no longer sorts the question again.
    topic_chosen = models.BooleanField(default=False)
    origin = models.CharField(
        max_length=6, choices=QuestionOrigin.choices, default=QuestionOrigin.PERSON
    )
    answer = models.TextField(blank=True, default="")
    answer_from = models.CharField(max_length=6, choices=AnswerFrom.choices, blank=True, default="")
    # For the person: what a filled answer came from, or what is missing.
    note = models.CharField(max_length=400, blank=True, default="")
    # The bullets a drafted answer cites, by id among the form's sources.
    cited = models.JSONField(default=list, blank=True)
    # apps.cv.claims.check_prose flags [{sentence, problems}], and problems of the answer as a
    # whole ("too_long", "not_an_option").
    flags = models.JSONField(default=list, blank=True)
    problems = models.JSONField(default=list, blank=True)
    # When the person marked the answer as entered on the employer's form. It is frozen then.
    used_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=models.Q(field_type__in=FieldType.values),
                name="form_question_field_type_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(topic__in=Topic.values), name="form_question_topic_valid"
            ),
            models.CheckConstraint(
                condition=models.Q(origin__in=QuestionOrigin.values),
                name="form_question_origin_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(answer_from__in=AnswerFrom.values),
                name="form_question_answer_from_valid",
            ),
            models.CheckConstraint(
                condition=~models.Q(label=""), name="form_question_label_not_empty"
            ),
            # Voluntary self-identification is never kept (ADR 0062), whoever writes it.
            models.CheckConstraint(
                condition=~models.Q(topic="demographic") | models.Q(answer=""),
                name="form_question_no_self_identification_kept",
            ),
        ]

    def __str__(self) -> str:
        return f"form question {self.pk}"


class ApplicationFacts(TenantModel):
    """What a person answers the same way on every form: where they live, their salary figures,
    their right to work. One row per person, the JSON validated on every read by
    ``apps.cv.facts.Facts``. Only code turns it into answers (ADR 0062)."""

    data = models.JSONField(default=dict, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints: ClassVar = [
            models.UniqueConstraint(fields=["user"], name="application_facts_one_per_user"),
        ]

    def __str__(self) -> str:
        return f"application facts {self.pk}"
