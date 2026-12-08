"""A tailored CV from start to finish: chosen lines, the person's decisions, a checked PDF.

A build freezes what it starts from (the roles, each line's source bullets, the header), so the
review and the PDF say the same thing whatever happens to the bank meanwhile. The PDF is made only
once the person has decided every line and the summary, and it holds only:

- a rewrite that ``apps.cv.claims`` found no problem with (the database refuses any other),
- or the source bullets in the person's own words, exactly as the bank had them;
- above them, the writer's summary when it passed ``apps.cv.rewriting.check_summary`` and the
  person chose it, their own summary, or none.

Its skills line is the build's own, picked by the writer or ranked in code and adjusted by the
person, and it prints only the skills tagged on the bullets the CV shows. Once the PDF passes
every check of ``apps.cv.pdf`` and ``apps.cv.canadian`` it is stored as one of the application's
documents: that is the version sent.
"""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from collections.abc import Iterable
from datetime import date
from typing import Any

from apps.applications.models import Application
from apps.cv import canadian, claims, details, rewriting, selection
from apps.cv.claims import Source
from apps.cv.document import Bullet, CvDocument, Entry, Language, Section, SectionKind, period
from apps.cv.models import CvBuild, CvLine, Decision, PostingAnalysis
from apps.cv.pdf import PdfFacts, Rendered, Renderer, WeasyRenderer, fit, read_pdf
from apps.cv.rewriting import OwnWords, SummarySentence
from apps.documents.models import Document, DocumentKind
from apps.documents.store import document_store
from apps.experience.models import ExperienceBullet, RoleKind

# The most a skills line may hold, whoever chose it.
MAX_SKILLS = 20

_SECTION_OF: dict[str, SectionKind] = {
    RoleKind.WORK: "experience",
    RoleKind.PROJECT: "projects",
    RoleKind.EDUCATION: "education",
    RoleKind.VOLUNTEER: "volunteering",
    RoleKind.OTHER: "other",
}
_SECTION_ORDER: tuple[SectionKind, ...] = (
    "experience",
    "projects",
    "education",
    "volunteering",
    "other",
)


class CannotStart(ValueError):
    """Why a CV cannot be started yet; the message is for the person."""


def language_for(analysis: PostingAnalysis) -> Language:
    return "fr-CA" if analysis.language == "fr" else "en-CA"


def start(application: Application, analysis: PostingAnalysis, language: Language) -> CvBuild:
    """In a tenant context: choose the lines and freeze what the build starts from."""
    found = details.load()
    if not found.name:
        raise CannotStart("Add your name under Settings → CV details first.")
    if analysis.extraction is None:
        raise CannotStart("Read the posting against your bank first.")
    roles, picks = selection.pick(analysis.track, analysis.extraction, analysis.verdicts)
    if not picks:
        raise CannotStart("No bullet of your bank counts toward this track yet.")
    build = CvBuild.objects.create(
        application=application,
        track=analysis.track,
        language=language,
        header=found.model_dump(),
        roles=[
            {
                "id": role.pk,
                "kind": role.kind,
                "title": role.title,
                "organisation": role.organisation,
                "location": role.location,
                "started": role.started,
                "ended": role.ended,
                "is_current": role.is_current,
            }
            for role in roles
        ],
        stack=list(analysis.extraction.get("stack", [])),
    )
    order: dict[int, int] = {}
    for priority, chosen in enumerate(picks):
        bullet = chosen.bullet
        CvLine.objects.create(
            build=build,
            role_id=bullet.role_id,
            sources=[
                {
                    "id": bullet.pk,
                    "text": bullet.text,
                    "evidence_level": bullet.evidence_level,
                    "skills": list(bullet.skills),
                    "metrics": list(bullet.metrics),
                }
            ],
            evidence_level=bullet.evidence_level,
            requirement_ids=chosen.requirement_ids,
            priority=priority,
            position=order.setdefault(bullet.role_id, 0),
        )
        order[bullet.role_id] += 1
    return build


def role_words(build: CvBuild) -> dict[int, str]:
    return {role["id"]: f"{role['title']} {role['organisation']}" for role in build.roles}


def language_of(build: CvBuild) -> Language:
    return "fr-CA" if build.language == "fr-CA" else "en-CA"


def vocabulary(build: CvBuild) -> list[str]:
    """In a tenant context: every skill the bank or the posting names. A line may use one only
    when its own bullets carry it (apps.cv.claims)."""
    named = {
        skill.casefold(): skill
        for skills in ExperienceBullet.objects.values_list("skills", flat=True)
        for skill in skills
    }
    for term in build.stack:
        named.setdefault(term.casefold(), term)
    return sorted(named.values(), key=str.casefold)


def given_sources(build: CvBuild, lines: Iterable[CvLine]) -> dict[int, Source]:
    """Every bullet the build rests on, by id, as frozen in its lines."""
    words = role_words(build)
    return {
        source.id: source
        for line in lines
        for source in rewriting.source_of(line, words.get(line.role_id, ""))
    }


def check_summary_of(build: CvBuild, lines: list[CvLine], terms: list[str]) -> None:
    """Hold the proposed summary to its bullets and to the person's words as they now stand.

    Run when the proposal arrives and again whenever the person adjusts the header, since a
    sentence may rest on their own summary. One that no longer passes cannot stay chosen: its
    decision goes back to pending. Nothing here saves.
    """
    if not build.summary_proposed:
        build.summary_problems = []
        return
    problems = rewriting.check_summary(
        [SummarySentence.stored(entry) for entry in build.summary_sentences],
        given_sources(build, lines),
        OwnWords.of(build.header),
        language=language_of(build),
        vocabulary=terms,
        role_words=role_words(build).values(),
    )
    build.summary_problems = list(problems)
    if problems and build.summary_decision == Decision.REWRITE:
        build.summary_decision = Decision.PENDING


def propose_summary(
    build: CvBuild, sentences: list[SummarySentence], lines: list[CvLine], terms: list[str]
) -> None:
    """Attach the writer's summary, checked. A proposal waits for the person's choice, unless it
    is their own summary returned as it was, which is already what the CV uses."""
    # The text is made from the sentences kept, so that what is checked again later is what is
    # shown. Past six sentences it is refused as too long anyway.
    kept = sentences[:12]
    build.summary_sentences = [sentence.to_store() for sentence in kept]
    build.summary_proposed = rewriting.summary_text(kept)
    check_summary_of(build, lines, terms)
    own = OwnWords.of(build.header).summary
    build.summary_decision = (
        Decision.PENDING
        if build.summary_proposed and build.summary_proposed != own
        else Decision.ORIGINAL
    )


def summary_of(build: CvBuild) -> str:
    """What the CV prints as its summary, by the person's decision."""
    if build.summary_decision == Decision.REWRITE:
        return build.summary_proposed if not build.summary_problems else ""
    if build.summary_decision == Decision.ORIGINAL:
        return details.Details.model_validate(build.header).summary
    return ""


def to_decide(build: CvBuild, lines: list[CvLine]) -> int:
    """The lines, and the summary, still waiting for the person."""
    return undecided(lines) + (build.summary_decision == Decision.PENDING)


# --- From decisions to a document


def shown_texts(line: CvLine) -> list[str]:
    """What a decided line puts on the CV."""
    if line.decision == Decision.REWRITE and line.proposed and not line.problems:
        return [line.proposed]
    if line.decision == Decision.ORIGINAL:
        return [source["text"] for source in line.sources]
    return []


def tagged_on(lines: Iterable[CvLine]) -> dict[str, str]:
    """The skills these lines' bullets are tagged with, by their folded name."""
    tagged: dict[str, str] = {}
    for line in lines:
        for source in line.sources:
            for skill in source.get("skills", []):
                if skill.strip():
                    tagged.setdefault(skill.strip().casefold(), skill.strip())
    return tagged


def _every_skill(build: CvBuild, lines: Iterable[CvLine]) -> list[str]:
    """Every skill on these lines, the posting's tools first, then alphabetically: the skills
    line of a build made before the writer picked one."""
    tagged = tagged_on(lines)
    first = [tagged[term.casefold()] for term in build.stack if term.casefold() in tagged]
    rest = sorted((skill for key, skill in tagged.items() if skill not in first), key=str.casefold)
    return list(dict.fromkeys([*first, *rest]))[:MAX_SKILLS]


def ranked_skills(
    build: CvBuild, lines: list[CvLine], requirements: list[dict[str, Any]]
) -> list[str]:
    """Code's skills line, when the writer picked none: the posting's tools in its order; then
    the skills a must-have names, then those a nice-to-have names; then the skills of lines that
    answer a must-have; then the rest. Within each, the most used first."""
    tagged = tagged_on(lines)
    used: Counter[str] = Counter(key for line in lines for key in tagged_on([line]))
    musts = {r["id"] for r in requirements if r.get("importance") == "must"}
    answering = {
        key for line in lines if musts & set(line.requirement_ids) for key in tagged_on([line])
    }
    stack = [term.casefold() for term in build.stack]

    def rank(key: str) -> tuple[int, int]:
        if key in stack:
            return (0, stack.index(key))
        named = [r for r in requirements if claims.mentions(r.get("quote", ""), tagged[key])]
        if any(r.get("importance") == "must" for r in named):
            return (1, 0)
        if named:
            return (2, 0)
        return (3, 0) if key in answering else (4, 0)

    order = sorted(tagged, key=lambda key: (rank(key), -used[key], key))
    return [tagged[key] for key in order][: rewriting.MAX_PICKED_SKILLS]


def chosen_skills(build: CvBuild, lines: list[CvLine]) -> list[str]:
    """The build's skills line before it is held to the lines shown."""
    if build.skills is None:
        return _every_skill(build, (line for line in lines if line.decision != Decision.DROP))
    return [str(skill) for skill in build.skills]


def skills_of(build: CvBuild, lines: list[CvLine]) -> list[str]:
    """The skills line the CV prints: the build's own, kept to the skills tagged on the bullets
    it shows. Never a skill the shown bullets are not tagged with."""
    shown = [line for line in lines if shown_texts(line)]
    if build.skills is None:
        return _every_skill(build, shown)
    tagged = tagged_on(shown)
    return [skill for skill in chosen_skills(build, lines) if skill.casefold() in tagged]


def document_of(build: CvBuild, lines: list[CvLine]) -> CvDocument:
    language = language_of(build)
    found = details.Details.model_validate(build.header)
    by_role: dict[int, list[CvLine]] = {}
    for line in sorted(lines, key=lambda line: (line.position, line.pk or 0)):
        by_role.setdefault(line.role_id, []).append(line)
    sections: dict[SectionKind, list[Entry]] = {}
    for role in build.roles:
        bullets = [
            Bullet(text=text, priority=line.priority, key=f"{line.pk}:{index}")
            for line in by_role.get(role["id"], [])
            for index, text in enumerate(shown_texts(line))
        ]
        sections.setdefault(_SECTION_OF.get(role["kind"], "other"), []).append(
            Entry(
                title=role["title"],
                organisation=role["organisation"],
                location=role["location"],
                period=period(role["started"], role["ended"], role["is_current"], language),
                bullets=bullets,
            )
        )
    return CvDocument(
        language=language,
        header=details.header(found),
        summary=summary_of(build),
        sections=[
            Section(kind=kind, entries=sections[kind])
            for kind in _SECTION_ORDER
            if kind in sections
        ],
        skills=skills_of(build, lines),
        languages=found.languages,
    )


# The renderer and the reader, named here so that tests can stand in for the libraries.
def make_renderer() -> Renderer:
    return WeasyRenderer()


def read_back(data: bytes) -> PdfFacts:
    return read_pdf(data)


def lay_out(cv: CvDocument) -> Rendered:
    """Outside any tenant context: the slow part, the layout and the checks."""
    return fit(cv, make_renderer(), reader=read_back)


def problems_of(cv: CvDocument, rendered: Rendered) -> list[str]:
    return [*rendered.problems, *canadian.problems(cv)]


def filename(application: Application, today: date) -> str:
    company = re.sub(r"[^a-z0-9]+", "-", application.company_name.lower()).strip("-")[:60]
    return f"cv-{company or 'application'}-{today.isoformat()}.pdf"


def file_pdf(build: CvBuild, rendered: Rendered, today: date) -> Document:
    """In a tenant context: keep the PDF with the application, as the CV sent."""
    document = Document.objects.create(
        application=build.application,
        kind=DocumentKind.CV,
        filename=filename(build.application, today),
        content_type="application/pdf",
        size=len(rendered.pdf),
        sha256=hashlib.sha256(rendered.pdf).hexdigest(),
    )
    document_store().save(document, rendered.pdf)
    return document


def dropped_lines(rendered: Rendered) -> list[int]:
    """The lines the fitting left out, by id, once each, in the order they went."""
    return list(dict.fromkeys(int(key.split(":", 1)[0]) for key in rendered.dropped))


def undecided(lines: list[CvLine]) -> int:
    return sum(line.decision == Decision.PENDING for line in lines)
