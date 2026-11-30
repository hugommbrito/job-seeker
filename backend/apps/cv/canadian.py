"""The Canadian format: what a CV here leaves out.

Employers in Canada do not ask for a photo, a date of birth or age, a marital status, or a
social insurance number, and a CV that carries them is read as foreign or careless. The CV
document has no field for any of them (``apps.cv.document``) and the template draws no image.
What is left is free text a person typed into the header or the summary, which this checks.

Only the header and the summary are read. A bullet comes from the person's reviewed bank and
says what they did; "born out of a hackathon" in one is not a date of birth.
"""

from __future__ import annotations

import re

from apps.cv.document import CvDocument

# Each with the reason a person is shown. English and French, because a CV may be in either.
_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "date_of_birth",
        re.compile(
            r"\b(date of birth|birth ?date|d\.?o\.?b\.?|born (on|in)|date de naissance|"
            r"née? (le|en))\b",
            re.IGNORECASE,
        ),
    ),
    (
        "age",
        re.compile(r"\b(age|âge)\s*:?\s*\d{2}\b|\b\d{2}\s*(years old|ans)\b", re.IGNORECASE),
    ),
    (
        "marital_status",
        re.compile(
            r"\b(marital status|married|divorced|widowed|état civil|mariée?|divorcée?|"
            r"célibataire|veuve?)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "social_insurance_number",
        re.compile(
            r"\b(social insurance|S\.?I\.?N\.?\s*:|assurance sociale|N\.?A\.?S\.?\s*:)",
            re.IGNORECASE,
        ),
    ),
    ("photo", re.compile(r"\b(photo|photograph|headshot)\b", re.IGNORECASE)),
)


def problems(cv: CvDocument) -> list[str]:
    """Machine-readable reasons this CV breaks the Canadian format, in a fixed order."""
    header = cv.header
    text = "\n".join(
        [
            header.name,
            header.headline,
            header.location,
            header.email,
            header.phone,
            *header.links,
            cv.summary,
        ]
    )
    return [reason for reason, pattern in _PATTERNS if pattern.search(text)]
