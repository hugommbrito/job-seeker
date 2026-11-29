"""Facts a posting states in plain words, read by rules and never by a model.

Ported in spirit from the rental monitor's `extraction/rules.ts`. One law holds throughout: a
rule returns nothing when the text is silent. It never guesses, because the filters eliminate
only on a known fact (project rule 2), and a guess that eliminates is a posting lost in silence.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal

# Checked in this order: the first that the title contains is its level. "Senior Manager" is a
# manager; "Staff Engineer" is staff; a bare "Engineer" is nothing this can tell.
_SENIORITY: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (level, re.compile(pattern, re.IGNORECASE))
    for level, pattern in (
        ("director", r"\b(director|head of|vp|vice[- ]president|chief)\b"),
        ("manager", r"\b(manager|gestionnaire)\b"),
        ("principal", r"\bprincipal\b"),
        ("staff", r"\bstaff\b"),
        ("senior", r"\b(senior|sr\.?|lead|sénior)\b"),
        ("intern", r"\b(intern|internship|co-?op|stagiaire|stage)\b"),
        ("junior", r"\b(junior|jr\.?|entry[- ]level|new grad(uate)?|débutant)\b"),
        ("intermediate", r"\b(intermediate|mid[- ]level|intermédiaire)\b"),
    )
)


def seniority_from_title(title: str) -> str | None:
    """The level a title names outright, or None. Never inferred from years or pay."""
    for level, pattern in _SENIORITY:
        if pattern.search(title):
            return level
    return None


@dataclass(frozen=True)
class TextSalary:
    low: Decimal
    high: Decimal
    currency: str
    period: str


_NUMBER = r"\d{1,3}(?:[,\s]\d{3})+|\d+(?:\.\d+)?"
_SIGN = r"C\$|CA\$|CAD\s?\$?|US\$|USD\s?\$?|\$"
# A range with a currency sign on its first amount: "$95,000 - $115,000", "CA$90k to 110k".
_RANGE = re.compile(
    rf"(?P<prefix>{_SIGN})\s*(?P<low>{_NUMBER})\s*(?P<low_k>[kK])?"
    # A hyphen, an en dash or an em dash, or the word for one.
    r"\s*(?:-|\u2013|\u2014|to|and|à|au)\s*"
    rf"(?:{_SIGN})?\s*(?P<high>{_NUMBER})\s*(?P<high_k>[kK])?"
    r"(?P<tail>[^.\n]{0,40})"
)
_CURRENCY_AFTER = re.compile(r"^\s*\(?\b(CAD|USD)\b", re.IGNORECASE)
_HOURLY = re.compile(r"\b(per hour|an hour|hourly|/\s?h(ou)?r|de l'heure|/\s?h)\b", re.IGNORECASE)


def _amount(digits: str, thousands: str | None) -> Decimal:
    value = Decimal(re.sub(r"[,\s]", "", digits))
    return value * 1000 if thousands else value


def salary_from_text(text: str) -> TextSalary | None:
    """The first pay range the text states with a currency sign, or None.

    Only a range, and only with its currency sign: a lone figure in a posting is as often a
    bonus, a budget or a headcount as it is a salary.
    """
    for match in _RANGE.finditer(text):
        low = _amount(match["low"], match["low_k"])
        # "90 - 110k": the thousands apply to both ends.
        low_k = match["low_k"] or (match["high_k"] if low < 1000 else None)
        low = _amount(match["low"], low_k)
        high = _amount(match["high"], match["high_k"])
        if high < low or low <= 0:
            continue
        hourly = bool(_HOURLY.search(match["tail"]))
        if hourly:
            period = "hour"
        elif low >= 10_000:
            # A figure this size can only be a year's pay.
            period = "year"
        else:
            # "$40 - $55" with no unit: could be hourly, could be thousands. Not a known fact.
            continue
        prefix = match["prefix"].upper()
        # A bare dollar sign is taken as the local dollar only by the caller, who knows where
        # the posting is from; here it is left unnamed.
        currency = "USD" if prefix.startswith("US") else "CAD" if "C" in prefix else ""
        if not currency:
            named = _CURRENCY_AFTER.search(match["tail"])
            currency = named[1].upper() if named else ""
        return TextSalary(low, high, currency, period)
    return None


_FRENCH = re.compile(
    r"\b(nous|vous|notre|votre|être|avec|pour|dans|les|des|une|et|expérience|équipe|poste)\b",
    re.IGNORECASE,
)
_ENGLISH = re.compile(
    r"\b(the|and|with|you|our|your|for|will|are|experience|team|role|this|that)\b",
    re.IGNORECASE,
)


def language_of(text: str) -> str:
    """ "en" or "fr" when the text is plainly one of them, otherwise empty."""
    sample = text[:4000]
    french, english = len(_FRENCH.findall(sample)), len(_ENGLISH.findall(sample))
    if french + english < 12:
        return ""
    if french > 2 * english:
        return "fr"
    if english > 2 * french:
        return "en"
    return ""
