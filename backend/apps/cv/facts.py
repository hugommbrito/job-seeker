"""What code answers on an application form, from the person's own rows (ADR 0062).

A form's questions about the person's circumstances (the salary they ask for, their right to
work in a country, where they live, when they can start) have one true answer that only the
person knows. A model asked them would guess, so none is: code fills them from the person's
application facts, their CV details and, when those say nothing, an answer of the same kind
they kept. What is missing stays empty, with a note that says what to add. Amounts are never
converted between currencies.

Questions that are not the app's to answer get a note and nothing else: how the person heard of
the job, a file to upload, and voluntary self-identification, which is never kept.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Annotated, Literal

import pydantic
from pydantic import Field, StringConstraints

from apps.cv.details import Details
from apps.cv.models import AnswerKind, ApplicationFacts, FieldType, Topic
from apps.profiles.settings import read

Short = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)]
FormLanguage = Literal["en", "fr"]


class Strict(pydantic.BaseModel):
    model_config = pydantic.ConfigDict(extra="forbid")


class SalaryFigure(Strict):
    """What the person asks for in one currency and period: an amount, or a range from it."""

    currency: Annotated[str, StringConstraints(strip_whitespace=True, to_upper=True)] = "CAD"
    period: Literal["year", "month", "hour"] = "year"
    amount: Annotated[int, Field(ge=1, le=100_000_000)]
    up_to: Annotated[int, Field(ge=1, le=100_000_000)] | None = None

    @pydantic.field_validator("currency")
    @classmethod
    def _three_letters(cls, value: str) -> str:
        if not re.fullmatch(r"[A-Z]{3}", value):
            raise ValueError("a currency is three letters, as CAD or USD")
        return value

    @pydantic.model_validator(mode="after")
    def _a_range_goes_up(self) -> SalaryFigure:
        if self.up_to is not None and self.up_to < self.amount:
            raise ValueError("the upper end of a range is at least its amount")
        return self


class WorkRight(Strict):
    country: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
    status: Literal["citizen", "permanent_resident", "work_permit", "none"]
    needs_sponsorship: bool = False


class Facts(Strict):
    # "City, province, country": where the person lives, or will live for this work.
    residence: Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)] = ""
    relocation: Literal["", "yes", "no", "depends"] = ""
    relocation_note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)] = ""
    # When they can start, in their words: "Two weeks after an offer".
    start: Short = ""
    salaries: Annotated[list[SalaryFigure], Field(max_length=6)] = Field(default_factory=list)
    work_rights: Annotated[list[WorkRight], Field(max_length=6)] = Field(default_factory=list)


def load() -> Facts:
    """In a tenant context: the person's facts, or empty ones."""
    row = ApplicationFacts.objects.first()
    return read(Facts, row.data if row else {}, f"application facts {row.pk if row else 'none'}")


def save(facts: Facts) -> Facts:
    """In a tenant context."""
    ApplicationFacts.objects.update_or_create(defaults={"data": facts.model_dump()})
    return facts


# --- Reading a question


def fold(text: str) -> str:
    """Case and accents ignored, as the rules read a question."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


_YES = {"en": "Yes", "fr": "Oui"}
_NO = {"en": "No", "fr": "Non"}
_YES_WORDS = frozenset({"yes", "oui"})
_NO_WORDS = frozenset({"no", "non"})


def _first_word(text: str) -> str:
    words = fold(text).split()
    return words[0].strip(".,;:!?()") if words else ""


def is_yes_or_no(text: str) -> bool:
    return _first_word(text) in _YES_WORDS | _NO_WORDS


def option_for(options: Sequence[str], yes: bool) -> str | None:
    """The question's own option that says yes (or no), when it has one."""
    wanted = _YES_WORDS if yes else _NO_WORDS
    return next((option for option in options if _first_word(option) in wanted), None)


def _yes_no(yes: bool, options: Sequence[str], language: FormLanguage) -> str:
    return option_for(options, yes) or (_YES if yes else _NO)[language]


# --- Salary

_CODES = re.compile(
    r"(?<![A-Za-z])(CAD|USD|EUR|GBP|AUD|NZD|CHF|BRL|MXN|INR|SGD|JPY|SEK|NOK|DKK|PLN)(?![A-Za-z])",
    re.IGNORECASE,
)
_CURRENCY_WORDS = {
    "canadian dollar": "CAD",
    "dollars canadiens": "CAD",
    "dollar canadien": "CAD",
    "us dollar": "USD",
    "u.s. dollar": "USD",
    "american dollar": "USD",
    "dollars americains": "USD",
    "euro": "EUR",
    "pound sterling": "GBP",
    "british pound": "GBP",
}
_CURRENCY_SIGNS = {"C$": "CAD", "CA$": "CAD", "US$": "USD", "€": "EUR", "£": "GBP", "R$": "BRL"}
_HOURLY = re.compile(r"\b(hour|hourly|per h|heure|horaire)\b|/\s*h(r|our)?\b")
_MONTHLY = re.compile(r"\b(month|monthly|mois|mensuel(le)?)\b")


def currencies_in(text: str) -> list[str]:
    found = [code.upper() for code in _CODES.findall(text)]
    folded = fold(text)
    found += [code for words, code in _CURRENCY_WORDS.items() if words in folded]
    found += [code for sign, code in _CURRENCY_SIGNS.items() if sign in text]
    return list(dict.fromkeys(found))


def period_in(text: str) -> Literal["year", "month", "hour"]:
    folded = fold(text)
    if _HOURLY.search(folded):
        return "hour"
    if _MONTHLY.search(folded):
        return "month"
    return "year"


_PERIOD_WORDS = {
    "en": {"year": "per year", "month": "per month", "hour": "per hour"},
    "fr": {"year": "par année", "month": "par mois", "hour": "de l’heure"},
}


def _amount(value: int, language: FormLanguage) -> str:
    grouped = f"{value:,}"
    return grouped.replace(",", "\u00a0") if language == "fr" else grouped


def say_salary(figure: SalaryFigure, language: FormLanguage) -> str:
    period = _PERIOD_WORDS[language][figure.period]
    low = _amount(figure.amount, language)
    if language == "fr":
        if figure.up_to and figure.up_to != figure.amount:
            return f"De {low} à {_amount(figure.up_to, language)} {figure.currency} {period}"
        return f"{low} {figure.currency} {period}"
    if figure.up_to and figure.up_to != figure.amount:
        return f"{figure.currency} {low} to {_amount(figure.up_to, language)} {period}"
    return f"{figure.currency} {low} {period}"


# --- Countries

# Folded names a person may write a country as, and the forms a question may name it by. Short
# forms are matched as written, so "US" is the country and "us" is the pronoun.
_COUNTRIES: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "canada": (("canada", "canadian", "canadien", "canadienne"), ()),
    "united states": (
        ("united states", "united states of america", "etats-unis", "american citizen"),
        ("US", "USA", "U.S.", "U.S.A."),
    ),
    "united kingdom": (
        ("united kingdom", "great britain", "britain", "british", "england", "royaume-uni"),
        ("UK", "U.K."),
    ),
}


def country_key(name: str) -> str:
    folded = fold(name).strip()
    for key, (words, short) in _COUNTRIES.items():
        if folded == key or folded in words or name.strip() in short:
            return key
    return folded


def _names_country(text: str, key: str) -> bool:
    folded = fold(text)
    words, short = _COUNTRIES.get(key, ((key,), ()))
    if any(re.search(rf"(?<![\w]){re.escape(word)}(?![\w])", folded) for word in (key, *words)):
        return True
    return any(re.search(rf"(?<![\w.]){re.escape(form)}(?![\w])", text) for form in short)


def countries_named(text: str, rights: Sequence[WorkRight]) -> tuple[list[WorkRight], list[str]]:
    """The person's work rights for the countries the question names, and any other country it
    names that the person has none on file for."""
    mine = [right for right in rights if _names_country(text, country_key(right.country))]
    have = {country_key(right.country) for right in rights}
    others = [key for key in _COUNTRIES if key not in have and _names_country(text, key)]
    return mine, others


_STATUS_WORDS = {
    "en": {
        "citizen": "Yes, as a citizen.",
        "permanent_resident": "Yes, as a permanent resident.",
        "work_permit": "Yes, with a work permit.",
        "none": "No.",
    },
    "fr": {
        "citizen": "Oui, j’ai la citoyenneté.",
        "permanent_resident": "Oui, j’ai la résidence permanente.",
        "work_permit": "Oui, avec un permis de travail.",
        "none": "Non.",
    },
}

# --- Links

_SITES = {"linkedin": "linkedin.com", "github": "github.com", "gitlab": "gitlab.com"}


# --- Filling


@dataclass(frozen=True)
class Kept:
    """An answer the person kept (``apps.cv.models.Answer``), as code reads it."""

    id: int
    kind: str
    question: str
    text: str
    language: str


@dataclass(frozen=True)
class Filled:
    text: str
    # For the person: where the text came from, or what is missing and where to add it.
    note: str
    # "fact", "saved", or "" when nothing was filled.
    source: str = ""


FACTS_PAGE = "Settings → Application facts"
ONLY_YOU = "Only you can answer this one."
SELF_IDENTIFICATION = (
    "Voluntary self-identification: answer it on the form yourself, or decline to. "
    "This app neither drafts nor keeps an answer to it."
)
FILE_NOTE = "Upload the CV or cover letter filed with this application (Documents sent)."

# The kind of kept answer that may stand in for a missing fact.
_KEPT_KIND = {
    Topic.SALARY: AnswerKind.SALARY,
    Topic.START_DATE: AnswerKind.AVAILABILITY,
    Topic.WORK_AUTHORISATION: AnswerKind.AUTHORISATION,
    Topic.SPONSORSHIP: AnswerKind.AUTHORISATION,
}


@dataclass(frozen=True)
class Question:
    """What code reads of a form's question."""

    topic: str
    label: str
    hint: str = ""
    field_type: str = FieldType.TEXT
    options: tuple[str, ...] = ()

    @property
    def words(self) -> str:
        return f"{self.label} {self.hint}"

    @property
    def wants_yes_or_no(self) -> bool:
        if self.field_type == FieldType.YES_NO:
            return True
        return self.field_type == FieldType.CHOICE and (
            option_for(self.options, True) is not None or not self.options
        )


def _salary(question: Question, facts: Facts, language: FormLanguage) -> Filled:
    if not facts.salaries:
        return Filled("", f"No salary figure yet: add one under {FACTS_PAGE}.")
    named = currencies_in(question.words)
    period = period_in(question.words)
    candidates = [figure for figure in facts.salaries if not named or figure.currency in named]
    if not candidates:
        return Filled(
            "",
            f"No salary figure in {', '.join(named)}: add one under {FACTS_PAGE}. "
            "Amounts are never converted.",
        )
    if not named and len({figure.currency for figure in candidates}) > 1:
        held = ", ".join(sorted({figure.currency for figure in candidates}))
        return Filled("", f"The question names no currency and you have figures in {held}.")
    timed = [figure for figure in candidates if figure.period == period]
    if not timed:
        return Filled(
            "",
            f"No salary figure in {candidates[0].currency} {_PERIOD_WORDS['en'][period]}: "
            f"add one under {FACTS_PAGE}.",
        )
    figure = timed[0]
    note = f"From your application facts: {figure.currency}, {_PERIOD_WORDS['en'][period]}."
    if not named:
        note += f" The question names no currency; this is your figure in {figure.currency}."
    if question.field_type == FieldType.NUMBER:
        return Filled(str(figure.amount), note, "fact")
    return Filled(say_salary(figure, language), note, "fact")


def _right(question: Question, facts: Facts) -> tuple[list[WorkRight], str]:
    """The work rights the question is about, or why there are none to answer with."""
    if not facts.work_rights:
        return [], f"No work rights yet: add the countries under {FACTS_PAGE}."
    mine, others = countries_named(question.words, facts.work_rights)
    if mine:
        return mine, ""
    if others:
        names = ", ".join(name.title() for name in others)
        return [], f"You have no work rights on file for {names}: add them under {FACTS_PAGE}."
    if len(facts.work_rights) == 1:
        return list(facts.work_rights), ""
    held = ", ".join(right.country for right in facts.work_rights)
    return [], f"The question names no country, and you have work rights on file for {held}."


def _authorisation(question: Question, facts: Facts, language: FormLanguage) -> Filled:
    rights, why = _right(question, facts)
    if not rights:
        return Filled("", why)
    countries = ", ".join(right.country for right in rights)
    note = f"From your application facts: {countries}."
    allowed = any(right.status != "none" for right in rights)
    if question.wants_yes_or_no:
        return Filled(_yes_no(allowed, question.options, language), note, "fact")
    if len(rights) == 1:
        return Filled(_STATUS_WORDS[language][rights[0].status], note, "fact")
    text = " ".join(f"{right.country}: {_STATUS_WORDS[language][right.status]}" for right in rights)
    return Filled(text, note, "fact")


def _sponsorship(question: Question, facts: Facts, language: FormLanguage) -> Filled:
    rights, why = _right(question, facts)
    if not rights:
        return Filled("", why)
    countries = ", ".join(right.country for right in rights)
    needs = any(right.needs_sponsorship for right in rights)
    note = f"From your application facts: sponsorship for {countries}."
    if question.wants_yes_or_no or question.field_type in (FieldType.TEXT, FieldType.PARAGRAPH):
        return Filled(_yes_no(needs, question.options, language), note, "fact")
    return Filled("", note)


def _location(facts: Facts, details: Details) -> Filled:
    if facts.residence:
        return Filled(facts.residence, "From your application facts.", "fact")
    if details.location:
        return Filled(details.location, "From your CV details (location).", "fact")
    return Filled("", f"Add where you live under {FACTS_PAGE}.")


def _relocation(question: Question, facts: Facts, language: FormLanguage) -> Filled:
    if not facts.relocation:
        return Filled("", f"Say whether you would relocate under {FACTS_PAGE}.")
    note = "From your application facts."
    if facts.relocation == "depends":
        said = f" Your note: “{facts.relocation_note}”." if facts.relocation_note else ""
        if question.wants_yes_or_no or not facts.relocation_note:
            return Filled("", f"You said it depends: answer this one yourself.{said}")
        return Filled(facts.relocation_note, note, "fact")
    yes = facts.relocation == "yes"
    if question.wants_yes_or_no:
        return Filled(_yes_no(yes, question.options, language), note, "fact")
    word = (_YES if yes else _NO)[language]
    text = f"{word}. {facts.relocation_note}" if facts.relocation_note else f"{word}."
    return Filled(text, note, "fact")


def _start(question: Question, facts: Facts) -> Filled:
    if not facts.start:
        return Filled("", f"Say when you can start under {FACTS_PAGE}.")
    if question.wants_yes_or_no:
        return Filled("", f"Your start: “{facts.start}”. Answer yes or no yourself.")
    return Filled(facts.start, "From your application facts.", "fact")


def _link(question: Question, details: Details) -> Filled:
    folded = fold(question.words)
    links = [link for link in details.links if link]
    for site, domain in _SITES.items():
        if site in folded:
            found = next((link for link in links if domain in link.casefold()), None)
            if found:
                return Filled(found, "From your CV details (links).", "fact")
            return Filled("", f"No {domain} link under Settings → CV details.")
    others = [link for link in links if not any(d in link.casefold() for d in _SITES.values())]
    if others:
        return Filled(others[0], "From your CV details (links).", "fact")
    return Filled("", "No website link under Settings → CV details.")


def _kept(topic: str, kept: Sequence[Kept], language: FormLanguage) -> Kept | None:
    kind = _KEPT_KIND.get(Topic(topic))
    if kind is None:
        return None
    of_kind = [answer for answer in kept if answer.kind == kind]
    return next((a for a in of_kind if a.language == language), of_kind[0] if of_kind else None)


def fill(
    question: Question,
    *,
    facts: Facts,
    details: Details,
    kept: Sequence[Kept],
    language: FormLanguage,
) -> Filled | None:
    """The answer code gives a question, or None when its topic is the writer's to draft."""
    topic = question.topic
    if topic == Topic.PERSONAL:
        return Filled("", ONLY_YOU)
    if topic == Topic.DEMOGRAPHIC:
        return Filled("", SELF_IDENTIFICATION)
    if topic == Topic.DOCUMENT:
        return Filled("", FILE_NOTE)
    if topic == Topic.SALARY:
        filled = _salary(question, facts, language)
    elif topic == Topic.WORK_AUTHORISATION:
        filled = _authorisation(question, facts, language)
    elif topic == Topic.SPONSORSHIP:
        filled = _sponsorship(question, facts, language)
    elif topic == Topic.LOCATION:
        filled = _location(facts, details)
    elif topic == Topic.RELOCATION:
        filled = _relocation(question, facts, language)
    elif topic == Topic.START_DATE:
        filled = _start(question, facts)
    elif topic == Topic.LINKS:
        filled = _link(question, details)
    else:
        return None
    if filled.text:
        return filled
    # The facts say nothing: an answer of the same kind the person kept, as they wrote it.
    saved = _kept(topic, kept, language)
    if saved is not None:
        about = f"“{saved.question}”" if saved.question else "of the same kind"
        return Filled(saved.text, f"From your saved answer {about}.", "saved")
    return filled


def own_words(facts: Facts) -> list[str]:
    """The facts as lines of the person's own words, for the writer and for the checks."""
    lines = []
    if facts.residence:
        lines.append(f"Lives in: {facts.residence}")
    if facts.relocation:
        lines.append(f"Would relocate: {facts.relocation} {facts.relocation_note}".strip())
    if facts.start:
        lines.append(f"Can start: {facts.start}")
    lines += [f"Salary asked: {say_salary(figure, 'en')}" for figure in facts.salaries]
    lines += [
        f"Work rights in {right.country}: {right.status.replace('_', ' ')}"
        + (", needs sponsorship" if right.needs_sponsorship else "")
        for right in facts.work_rights
    ]
    return lines
