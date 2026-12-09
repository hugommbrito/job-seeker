"""Whether a rewritten CV line may stand: project rule 5, enforced in code.

The model proposes a line and names the bank bullets it was written from. Nothing it says about
itself is trusted. Code decides:

1. **Sources.** Every id it names is one of the bullets it was given, all from one role, and no
   bullet is used twice. A line with no source, or a bad one, has no claim to stand on.
2. **Evidence level.** The line's level is the lowest among its sources (``supervised`` below
   ``led`` below ``hands_on``), computed here; the model is not asked for one.
3. **Verbs.** The line opens with a verb from the list for its level or a lower one, in the CV's
   language, and no verb that only a higher level may use appears anywhere in it. A line resting
   on supervised work cannot say "Built".
4. **Numbers.** Every number in the line, in figures or in words, is one the sources state.
5. **Names.** Every name in the line (a capitalised word past the first, an acronym, a token that
   mixes letters and digits) appears in the sources: their text, their skills and numbers, or the
   role they belong to.
6. **Vocabulary.** A skill the person's bank or the posting names may appear only if a source
   bullet is tagged with it or says it. The posting's wish list cannot leak into the person's
   past.

Words a slash joins are read as if written apart, by every check: "JavaScript/TypeScript" stands
when the sources give both names, "designed/built" claims both verbs, "five/six" states both
numbers (ADR 0065).

Each failed check is a machine-readable problem. A line with any problem cannot be approved as
rewritten: the person may keep their own words or leave it out. The checks lean strict; a true
line they refuse costs a click, a false one let through would cost the person their credibility.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from apps.cv.document import Language

# From the least claimed to the most: what "the lowest level among the sources" is measured on.
LEVELS = ("supervised", "led", "hands_on")
MAX_CHARS = 350


@dataclass(frozen=True)
class Source:
    """One bank bullet a line may rest on, as it was when the line was proposed."""

    id: int
    role_id: int
    text: str
    evidence_level: str
    skills: tuple[str, ...] = ()
    metrics: tuple[str, ...] = ()
    # The role's title and organisation: naming one's own employer is not an invented name.
    role_words: str = ""


def lowest_level(levels: Iterable[str]) -> str:
    known = [level for level in levels if level in LEVELS]
    if not known:
        raise ValueError("no evidence level")
    return min(known, key=LEVELS.index)


# --- Verbs, by the level of involvement they claim. Each level may use its own and those of
# the levels below it. Past and present forms, because a current role's lines are often in the
# present tense.

_VERBS: dict[Language, dict[str, str]] = {
    "en-CA": {
        "supervised": """
            supervised supervise oversaw oversee oversees reviewed review reviews monitored monitor
            coordinated coordinate guided guide advised advise mentored mentor coached coach
            sponsored sponsor approved approve evaluated evaluate assessed assess tracked track
            facilitated facilitate supported support contributed contribute participated
            participate collaborated collaborate partnered partner liaised liaise audited audit
            validated validate verified verify consulted consult
        """,
        "led": """
            led lead leads directed direct headed head managed manage ran run owned own drove drive
            spearheaded spearhead championed champion organised organized organise organize
            planned plan prioritised prioritized prioritise prioritize hired hire recruited
            recruit launched launch established establish defined define steered steer
            orchestrated orchestrate delegated delegate scaled scale grew grow restructured
            restructure negotiated negotiate delivered deliver introduced introduce initiated
            initiate reduced reduce increased increase improved improve cut saved save halved
            doubled
        """,
        "hands_on": """
            built build implemented implement developed develop wrote write coded code programmed
            program designed design created create engineered engineer architected architect
            deployed deploy migrated migrate automated automate refactored refactor tested test
            debugged debug integrated integrate configured configure optimised optimized optimise
            optimize analysed analyzed analyse analyze modelled modeled model prototyped prototype
            shipped ship fixed fix maintained maintain operated operate administered administer
            installed install profiled profile trained train researched research measured measure
            documented document produced produce
        """,
    },
    "fr-CA": {
        "supervised": """
            supervisé supervise encadré encadre révisé révise examiné examine évalué évalue
            coordonné coordonne conseillé conseille accompagné accompagne suivi suit appuyé appuie
            soutenu soutient contribué contribue participé participe collaboré collabore validé
            valide approuvé approuve vérifié vérifie consulté consulte
        """,
        "led": """
            dirigé dirige géré gère mené mène piloté pilote orchestré orchestre organisé organise
            planifié planifie lancé lance établi établit défini définit recruté recrute priorisé
            priorise négocié négocie livré livre instauré instaure mis met réduit augmenté
            augmente amélioré améliore doublé
        """,
        "hands_on": """
            conçu conçoit développé développe programmé programme codé code implémenté implémente
            implanté implante construit construit créé crée rédigé rédige écrit déployé déploie
            migré migre automatisé automatise testé teste intégré intègre configuré configure
            optimisé optimise analysé analyse modélisé modélise réalisé réalise corrigé corrige
            maintenu maintient refactorisé élaboré élabore bâti prototypé produit documenté
        """,
    },
}

# Verbs so plainly about doing or leading the work that they may not appear anywhere in a line
# whose sources are below their level, not only at its start. Only forms that are hardly ever
# anything but a verb: "managed services" and "automated tests" are not claims.
_STRONG: dict[Language, dict[str, str]] = {
    "en-CA": {
        "led": "led spearheaded headed directed",
        "hands_on": """
            built wrote coded programmed implemented developed engineered architected debugged
            refactored deployed shipped prototyped designed created
        """,
    },
    "fr-CA": {
        "led": "dirigé piloté",
        "hands_on": "conçu développé programmé codé implémenté construit créé rédigé déployé",
    },
}


def _fold(word: str) -> str:
    """Case and accents ignored: "Élaboré" and "elabore" are one verb."""
    decomposed = unicodedata.normalize("NFKD", word.casefold())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def _words(text: str) -> frozenset[str]:
    return frozenset(_fold(word) for word in text.split())


def _parts(word: str) -> list[str]:
    """The words a slash joins, each read as if written apart: "JavaScript/TypeScript" names two
    languages and "designed/built" claims two verbs. The other marks a word may hold join a
    single name ("Node.js", "C#", "C++", "Scikit-learn", "O'Reilly"), whose pieces alone would
    name something else, so they are kept whole (ADR 0065)."""
    return [part for part in word.split("/") if part]


def _said(text: str) -> frozenset[str]:
    """The words a source uses, those a slash joins included."""
    return frozenset(_fold(part) for word in text.split() for part in _parts(word))


def allowed_verbs(level: str, language: Language) -> frozenset[str]:
    """The verbs a line at ``level`` may open with."""
    upto = LEVELS[: LEVELS.index(level) + 1]
    return frozenset().union(*(_words(_VERBS[language][name]) for name in upto))


def stronger_verbs(level: str, language: Language) -> frozenset[str]:
    """Verbs that claim more than ``level`` and may appear nowhere in its line."""
    above = LEVELS[LEVELS.index(level) + 1 :]
    return frozenset().union(*(_words(_STRONG[language].get(name, "")) for name in above))


def every_verb(language: Language) -> frozenset[str]:
    return allowed_verbs("hands_on", language)


def opening_verb(text: str, language: Language) -> str | None:
    """The listed verb a sentence opens with, case and accents ignored; None when it opens with
    any other word. In a CV, a sentence that opens with a verb claims it for the person. Of two
    verbs a slash joins, the first opens the sentence, as it would written apart."""
    words = text.split()
    parts = _parts(words[0].strip(".,;:!?")) if words else []
    first = _fold(parts[0]) if parts else ""
    return first if first in every_verb(language) else None


def said_words(text: str) -> frozenset[str]:
    """Every word of the text, case, accents and punctuation around it ignored, and those a
    slash joins one by one."""
    return frozenset(
        _fold(part) for word in text.split() for part in _parts(word.strip(".,;:!?()[]\"'“”"))
    )


# --- Reading a line

# A slash stays inside a token, so that a pair the sources write as one ("CI/CD") is found whole
# before its parts are looked for one by one (``_parts``).
_TOKEN = re.compile(r"[\w][\w.+#/'’-]*", re.UNICODE)
# Digits, with a comma or point inside, or a space before a group of three ("1 200", as French
# writes thousands). Two numbers a space apart stay two numbers.
_NUMBER = re.compile(r"\d+(?:[,.]\d+|[   ]\d{3}(?!\d))*")

_NUMBER_WORDS: dict[str, Decimal] = {
    word: Decimal(value)
    for value, words in {
        "2": "two deux double twice doubled doublé",
        "3": "three trois triple tripled triplé",
        "4": "four quatre quadrupled",
        "5": "five cinq",
        "6": "six",
        "7": "seven sept",
        "8": "eight huit",
        "9": "nine neuf",
        "10": "ten dix",
        "11": "eleven onze",
        "12": "twelve douze dozen douzaine",
        "13": "thirteen treize",
        "14": "fourteen quatorze",
        "15": "fifteen quinze",
        "16": "sixteen seize",
        "17": "seventeen",
        "18": "eighteen",
        "19": "nineteen",
        "20": "twenty vingt",
        "30": "thirty trente",
        "40": "forty quarante",
        "50": "fifty cinquante",
        "60": "sixty soixante",
        "100": "hundred hundreds cent cents",
        "1000": "thousand thousands mille",
        "1000000": "million millions",
        "1000000000": "billion billions milliard milliards",
        "0.5": "half halved moitié",
    }.items()
    for word in words.split()
}


def _value(figure: str) -> Decimal | None:
    """A number as written, in English or French conventions, as a value."""
    compact = re.sub(r"[   ]", "", figure)
    if re.fullmatch(r"\d{1,3}(,\d{3})+(\.\d+)?", compact):
        compact = compact.replace(",", "")
    elif re.fullmatch(r"\d{1,3}(\.\d{3})+(,\d+)?", compact):
        compact = compact.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"\d+,\d+", compact):
        compact = compact.replace(",", ".")
    try:
        return Decimal(compact).normalize()
    except InvalidOperation:
        return None


def numbers_in(text: str) -> set[Decimal]:
    """Every number the text states, in figures or in words."""
    found = {value for figure in _NUMBER.findall(text) if (value := _value(figure)) is not None}
    found |= {
        _NUMBER_WORDS[folded]
        for token in _TOKEN.findall(text)
        for part in _parts(token)
        if (folded := _fold(part.strip(".,;:'’"))) in _NUMBER_WORDS
    }
    return found


def _is_name(token: str, first: bool) -> bool:
    """A word that names something: capitalised past the first word, an acronym, a mix of
    letters and digits, or capitals inside the word ("PostgreSQL")."""
    letters = [char for char in token if char.isalpha()]
    if not letters:
        return False
    has_digit = any(char.isdigit() for char in token)
    inner_capital = any(char.isupper() for char in token[1:])
    return (
        (token[0].isupper() and not first)
        or inner_capital
        or (has_digit and bool(letters))
        or (len(letters) >= 2 and all(char.isupper() for char in letters))
    )


def names_in(text: str) -> list[str]:
    tokens = [token.rstrip(".,;:!?'’-/") for token in _TOKEN.findall(text)]
    return [token for index, token in enumerate(tokens) if token and _is_name(token, index == 0)]


def _contains_term(text: str, term: str) -> bool:
    """Whether the text has the term as a whole word. A term of three characters or fewer is
    matched with its capitals, so the language "Go" is not found in "go-to-market"."""
    pattern = r"(?<![\w])" + re.escape(term) + r"(?![\w])"
    flags = 0 if len(term) <= 3 else re.IGNORECASE
    return re.search(pattern, text, flags=flags) is not None


def mentions(text: str, term: str) -> bool:
    """Whether the text names the term as a whole word, as the vocabulary check reads it."""
    return _contains_term(text, term)


def _contains_name(text: str, name: str) -> bool:
    """Whether the text names it too, as a whole word, whatever its capitals."""
    pattern = r"(?<![\w])" + re.escape(name) + r"(?![\w])"
    return re.search(pattern, text, flags=re.IGNORECASE) is not None


def _names(text: str, name: str) -> bool:
    """Whether the text gives the name: whole, or, for names a slash joins, each one on its own,
    as if they were written apart. A part it lacks leaves the name ungiven."""
    parts = _parts(name)
    return _contains_name(text, name) or (
        len(parts) > 1 and all(_contains_name(text, part) for part in parts)
    )


def _shows(corpus: str, tagged: set[str], term: str) -> bool:
    """Whether the sources show the skill: tagged with it or saying it, or, for skills a slash
    joins, each one on its own."""

    def shown(skill: str) -> bool:
        return skill.casefold() in tagged or _contains_term(corpus, skill)

    parts = _parts(term)
    return shown(term) or (len(parts) > 1 and all(shown(part) for part in parts))


# --- The check


@dataclass(frozen=True)
class Verdict:
    level: str | None
    problems: tuple[str, ...]

    @property
    def may_stand(self) -> bool:
        return not self.problems


def check_line(
    text: str,
    source_ids: Sequence[int],
    given: dict[int, Source],
    *,
    language: Language,
    vocabulary: Iterable[str],
) -> Verdict:
    """Decide whether ``text``, written from ``source_ids``, may go on the CV as it is.

    ``given`` is every bullet the model was shown for this CV, by id; ``vocabulary`` is every
    skill the bank or the posting names. Returns the line's level (None when its sources are not
    sound) and its problems, in a fixed order.
    """
    problems: list[str] = []
    # A bullet mark the model added is not part of the line.
    line = " ".join(text.split()).lstrip("-•*–· ")
    if not line:
        return Verdict(None, ("empty",))
    if len(line) > MAX_CHARS:
        problems.append("too_long")

    ids = list(source_ids)
    sources = [given[source_id] for source_id in ids if source_id in given]
    if not ids or len(sources) != len(ids) or len(set(ids)) != len(ids):
        return Verdict(None, ("unknown_source", *problems))
    if len({source.role_id for source in sources}) > 1:
        return Verdict(None, ("mixed_roles", *problems))
    level = lowest_level(source.evidence_level for source in sources)

    # The line opens with one listed verb: two a slash joins ("Reviewed/approved") are not one.
    first = _fold(line.split()[0].strip(".,;:"))
    if first not in allowed_verbs(level, language):
        problems.append("verb_claims_more" if first in every_verb(language) else "verb_not_allowed")
    # Further in, a strong verb the sources do not use is a new claim, joined to another by a
    # slash or not. One they use describes what someone else did ("supervised the contractor who
    # built…") and may be kept.
    stronger = stronger_verbs(level, language) - _said(" ".join(s.text for s in sources))
    opening, *rest = [_parts(word.strip(".,;:")) for word in line.split()]
    later = [*opening[1:], *(part for parts in rest for part in parts)]
    if any(_fold(part) in stronger for part in later):
        problems.append("verb_claims_more")

    corpus = " ".join(
        [
            *(source.text for source in sources),
            *(skill for source in sources for skill in source.skills),
            *(metric for source in sources for metric in source.metrics),
            *(source.role_words for source in sources),
        ]
    )
    if not numbers_in(line) <= numbers_in(corpus):
        problems.append("number_not_in_sources")
    if any(not _names(corpus, name) for name in names_in(line)):
        problems.append("name_not_in_sources")

    tagged = {skill.casefold() for source in sources for skill in source.skills}
    for term in {term.strip() for term in vocabulary if term.strip()}:
        if _contains_term(line, term) and not _shows(corpus, tagged, term):
            problems.append("skill_not_on_sources")
            break

    return Verdict(level, tuple(dict.fromkeys(problems)))


# --- Prose: a cover letter is checked sentence by sentence

_SENTENCE = re.compile(r"(?<=[.!?])\s+")
# Capitalised for grammar, not because they name anything.
_GRAMMAR_CAPITALS = frozenset({"i", "i'm", "i’m", "i've", "i’ve", "i'd", "i’d", "i'll", "i’ll"})
# Words right before a verb that make the person its subject.
_FIRST_PERSON = frozenset(
    _fold(word)
    for word in [
        "i",
        "we",
        "i've",
        "i’ve",
        "we've",
        "we’ve",
        "have",
        "had",
        "j'ai",
        "j’ai",
        "ai",
        "avons",
    ]
)


@dataclass(frozen=True)
class Flag:
    sentence: str
    problems: tuple[str, ...]


def check_prose(
    text: str,
    sources: Sequence[Source],
    *,
    language: Language,
    vocabulary: Iterable[str],
    context: str = "",
    level: str | None = None,
) -> list[Flag]:
    """Flag each sentence of a letter that says more than its sources.

    Unlike a CV line, a letter is the person's to edit, so nothing here refuses: it names what to
    look at. ``context`` holds words a letter may use without a bullet behind them (the company,
    the role, the person's own details and answers). Numbers and names must come from the
    sources or that context; a skill must be on the sources, never only in the posting; and,
    when ``level`` is given, no verb may claim more than it.
    """
    corpus = " ".join(
        [
            *(source.text for source in sources),
            *(skill for source in sources for skill in source.skills),
            *(metric for source in sources for metric in source.metrics),
            *(source.role_words for source in sources),
        ]
    )
    known = f"{corpus} {context}"
    tagged = {skill.casefold() for source in sources for skill in source.skills}
    stronger = stronger_verbs(level, language) if level else frozenset()
    # A strong verb the sources use may describe someone else ("the contractor who built"),
    # unless the person is its subject ("I built", "j'ai conçu").
    said = _said(" ".join(source.text for source in sources))
    terms = {term.strip() for term in vocabulary if term.strip()}
    flags = []
    for sentence in _SENTENCE.split(" ".join(text.split())):
        if not sentence:
            continue
        problems = []
        if not numbers_in(sentence) <= numbers_in(known):
            problems.append("number_not_in_sources")
        names = [name for name in names_in(sentence) if name.casefold() not in _GRAMMAR_CAPITALS]
        if any(not _names(known, name) for name in names):
            problems.append("name_not_in_sources")
        if any(
            _contains_term(sentence, term) and not _shows(corpus, tagged, term) for term in terms
        ):
            problems.append("skill_not_on_sources")
        words = [word.strip(".,;:!?") for word in sentence.split()]
        # The word before two verbs a slash joins is the subject of both: "I designed/built".
        before = ["", *(_fold(word) for word in words)]
        if any(
            part in stronger and (part not in said or before[index] in _FIRST_PERSON)
            for index, word in enumerate(words)
            for part in map(_fold, _parts(word))
        ):
            problems.append("verb_claims_more")
        if problems:
            flags.append(Flag(sentence, tuple(problems)))
    return flags
