"""A tailored CV from start to finish: chosen lines, the person's decisions, a checked PDF.

A build freezes what it starts from (the roles, each line's source bullets, the header), so the
review and the PDF say the same thing whatever happens to the bank meanwhile. The PDF is made only
once the person has decided every line, and it holds only:

- a rewrite that ``apps.cv.claims`` found no problem with (the database refuses any other),
- or the source bullets in the person's own words, exactly as the bank had them.

Its skills line lists the skills tagged on the bullets it shows, nothing else. Once the PDF passes
every check of ``apps.cv.pdf`` and ``apps.cv.canadian`` it is stored as one of the application's
documents: that is the version sent.
"""

from __future__ import annotations

import hashlib
import re
from datetime import date

from apps.applications.models import Application
from apps.cv import canadian, details, selection
from apps.cv.document import Bullet, CvDocument, Entry, Language, Section, SectionKind, period
from apps.cv.models import CvBuild, CvLine, Decision, PostingAnalysis
from apps.cv.pdf import PdfFacts, Rendered, Renderer, WeasyRenderer, fit, read_pdf
from apps.documents.models import Document, DocumentKind
from apps.documents.store import document_store
from apps.experience.models import RoleKind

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


# --- From decisions to a document


def shown_texts(line: CvLine) -> list[str]:
    """What a decided line puts on the CV."""
    if line.decision == Decision.REWRITE and line.proposed and not line.problems:
        return [line.proposed]
    if line.decision == Decision.ORIGINAL:
        return [source["text"] for source in line.sources]
    return []


def skills_of(build: CvBuild, lines: list[CvLine]) -> list[str]:
    """The skills tagged on the bullets the CV shows: the posting's tools first, then the rest
    alphabetically. Never a skill the shown bullets are not tagged with."""
    tagged: dict[str, str] = {}
    for line in lines:
        if not shown_texts(line):
            continue
        for source in line.sources:
            for skill in source.get("skills", []):
                tagged.setdefault(skill.casefold(), skill)
    first = [tagged[term.casefold()] for term in build.stack if term.casefold() in tagged]
    rest = sorted((skill for key, skill in tagged.items() if skill not in first), key=str.casefold)
    return list(dict.fromkeys([*first, *rest]))[:MAX_SKILLS]


def document_of(build: CvBuild, lines: list[CvLine]) -> CvDocument:
    language: Language = "fr-CA" if build.language == "fr-CA" else "en-CA"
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
        summary=found.summary,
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
