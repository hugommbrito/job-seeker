"""Recognising the same company and the same job when a second source names them.

An aggregator names an employer in its own way and repeats jobs the employer's board already
lists. Rows are never merged: the aggregator's posting keeps its own row and points at the
board's with ``canonical_posting``, and the board's row, which has the whole description, is
the one that gets judged.

Every match here is exact after normalising. A near match is left unlinked: a wrong link would
hide a real posting behind another, and nobody would know.
"""

from __future__ import annotations

import re
import unicodedata

from apps.companies.models import Company
from apps.postings.models import JobPosting
from apps.sources.models import EmployerProbe, ProbeOutcome, Source

# How a company's legal form is written after its name. Dropped before comparing names, so
# "Example Corp." and "Example" are one company; nothing else about a name is dropped.
_LEGAL_FORMS = frozenset(
    {"inc", "incorporated", "ltd", "limited", "corp", "corporation", "llc", "ulc", "plc", "co"}
)
_NOT_WORD = re.compile(r"[^a-z0-9]+")


def _words(text: str) -> list[str]:
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return [word for word in _NOT_WORD.split(plain) if word]


def name_key(name: str) -> str:
    words = _words(name)
    while len(words) > 1 and words[-1] in _LEGAL_FORMS:
        words.pop()
    return " ".join(words)


def title_key(title: str) -> str:
    return " ".join(_words(title))


def company_named(name: str) -> Company | None:
    """The catalog's company of that name, when exactly one has it. Failing that, the company
    whose board was found for an employer of that name (apps.sources.discovery), which may go
    by another name in the catalog."""
    key = name_key(name)
    if not key:
        return None
    # The catalog is a few hundred companies at most; comparing in Python keeps one definition
    # of "same".
    same = [company for company in Company.objects.all() if name_key(company.name) == key]
    if len(same) == 1:
        return same[0]
    if same:
        return None
    probe = EmployerProbe.objects.filter(name_key=key, outcome=ProbeOutcome.FOUND).first()
    return probe.company if probe is not None else None


def link_duplicates(company: Company) -> int:
    """Point each aggregator posting of the company at the board posting it repeats."""
    originals: dict[str, list[JobPosting]] = {}
    for posting in JobPosting.objects.filter(company=company, closed_at__isnull=True).exclude(
        source=Source.ADZUNA
    ):
        originals.setdefault(title_key(posting.title), []).append(posting)

    linked = 0
    repeats = JobPosting.objects.filter(
        company=company, source=Source.ADZUNA, canonical_posting__isnull=True
    )
    for repeat in repeats:
        same_title = originals.get(title_key(repeat.title), [])
        if len(same_title) > 1:
            # One title open in several places: only the place can tell them apart.
            places = set(_words(repeat.city or repeat.location_text))
            same_title = [
                original
                for original in same_title
                if places & set(_words(" ".join([original.location_text, *original.locations])))
            ]
        if len(same_title) == 1:
            repeat.canonical_posting = same_title[0]
            repeat.save(update_fields=["canonical_posting"])
            linked += 1
    return linked
