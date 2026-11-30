"""What a CV holds once it is ready to be laid out: the one shape the template renders.

Everything about choosing and rewriting the lines happens before this point. Here a CV is
plain data: a header, sections of entries, a line of skills. The shape has no field for a
photo, a date of birth, an age or a marital status, because a Canadian CV leaves them out;
``apps.cv.canadian`` checks that none of them slipped into the free text either.

Each bullet carries the priority it was given when the lines were chosen. When the CV runs past
two pages, bullets are dropped from the highest number down (``apps.cv.pdf.fit``), so the
order of dropping is fixed before anything is laid out.
"""

from __future__ import annotations

from typing import Annotated, Literal

import pydantic
from pydantic import Field, StringConstraints

Language = Literal["en-CA", "fr-CA"]
LANGUAGES: tuple[Language, ...] = ("en-CA", "fr-CA")

Line = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)]
Text = Annotated[str, StringConstraints(strip_whitespace=True, max_length=1200)]


class Strict(pydantic.BaseModel):
    model_config = pydantic.ConfigDict(extra="forbid")


class Header(Strict):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    headline: Line = ""
    # A city and province at most. A street address is not asked for and not shown.
    location: Line = ""
    email: Line = ""
    phone: Annotated[str, StringConstraints(strip_whitespace=True, max_length=40)] = ""
    links: Annotated[list[Line], Field(max_length=4)] = Field(default_factory=list)


class Bullet(Strict):
    text: Text
    # Lower is more important. Bullets are dropped from the highest number down on overflow.
    priority: int = 0
    # Who the bullet is, for saying which ones were dropped. Never shown.
    key: str = ""


class Entry(Strict):
    title: Line
    organisation: Line = ""
    location: Line = ""
    # Already in words: "Mar 2021 – Present". See ``period``.
    period: Line = ""
    bullets: list[Bullet] = Field(default_factory=list)


SectionKind = Literal["experience", "projects", "education", "volunteering", "other"]


class Section(Strict):
    kind: SectionKind
    entries: list[Entry]


class CvDocument(Strict):
    language: Language = "en-CA"
    header: Header
    summary: Text = ""
    sections: list[Section] = Field(default_factory=list)
    skills: Annotated[list[Line], Field(max_length=60)] = Field(default_factory=list)
    # "English (native)", "French (B2)": the person's own words.
    languages: Annotated[list[Line], Field(max_length=8)] = Field(default_factory=list)

    def bullets(self) -> list[Bullet]:
        return [
            bullet
            for section in self.sections
            for entry in section.entries
            for bullet in entry.bullets
        ]

    def without(self, keys: set[str]) -> CvDocument:
        """The same CV with the bullets whose keys are given left out. An entry stays, even
        with no bullet left: the role itself is still true and still part of the record."""
        copy = self.model_copy(deep=True)
        for section in copy.sections:
            for entry in section.entries:
                entry.bullets = [bullet for bullet in entry.bullets if bullet.key not in keys]
        return copy


# --- Words that depend on the language. Kept here, in code, because they are the template's,
# not any person's.

HEADINGS: dict[Language, dict[str, str]] = {
    "en-CA": {
        "summary": "Summary",
        "experience": "Experience",
        "projects": "Projects",
        "education": "Education",
        "volunteering": "Volunteering",
        "other": "Other",
        "skills": "Skills",
        "languages": "Languages",
    },
    "fr-CA": {
        "summary": "Profil",
        "experience": "Expérience professionnelle",
        "projects": "Projets",
        "education": "Formation",
        "volunteering": "Bénévolat",
        "other": "Autres",
        "skills": "Compétences",
        "languages": "Langues",
    },
}

_MONTHS: dict[Language, tuple[str, ...]] = {
    "en-CA": ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"),
    "fr-CA": (
        "janv.", "févr.", "mars", "avr.", "mai", "juin",
        "juill.", "août", "sept.", "oct.", "nov.", "déc.",
    ),
}  # fmt: skip
_PRESENT: dict[Language, str] = {"en-CA": "Present", "fr-CA": "aujourd’hui"}


def month_year(value: str, language: Language) -> str:
    """ "2021" or "2021-03" in words, never more precise than it was given."""
    year, _, month = value.partition("-")
    if not month:
        return year
    return f"{_MONTHS[language][int(month) - 1]} {year}"


def period(started: str, ended: str, is_current: bool, language: Language) -> str:
    start = month_year(started, language) if started else ""
    end = _PRESENT[language] if is_current else (month_year(ended, language) if ended else "")
    if start and end and start != end:
        return f"{start} – {end}"
    return start or end
