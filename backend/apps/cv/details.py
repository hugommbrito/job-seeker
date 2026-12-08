"""What a person's CV says above the experience: their name, how to reach them, a headline.

All of it is the person's own words, typed in Settings and copied into each build, where it can
be adjusted for that one CV. Nothing here is generated. The Canadian format leaves out a photo,
a birth date, an age and a marital status; there is no field for them, and ``apps.cv.canadian``
checks the free text for them before a PDF is made.
"""

from __future__ import annotations

from typing import Annotated

import pydantic
from pydantic import Field, StringConstraints

from apps.cv.document import Header
from apps.cv.models import CvDetails
from apps.profiles.settings import read

Short = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)]


class Details(pydantic.BaseModel):
    model_config = pydantic.ConfigDict(extra="forbid")

    name: Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)] = ""
    headline: Short = ""
    # A city and province, at most.
    location: Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)] = ""
    email: Short = ""
    phone: Annotated[str, StringConstraints(strip_whitespace=True, max_length=40)] = ""
    links: Annotated[list[Short], Field(max_length=4)] = Field(default_factory=list)
    # "English (native)", "French (B2)".
    languages: Annotated[list[Short], Field(max_length=8)] = Field(default_factory=list)
    summary: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1200)] = ""

    @pydantic.field_validator("summary", mode="after")
    @classmethod
    def _one_paragraph(cls, value: str) -> str:
        # The CV prints the summary as one paragraph, so a line break pasted in from another
        # document would only show in the review, mid-sentence.
        return " ".join(value.split())


def load() -> Details:
    """In a tenant context: the person's details, or empty ones."""
    row = CvDetails.objects.first()
    return read(Details, row.data if row else {}, f"cv details {row.pk if row else 'none'}")


def save(details: Details) -> Details:
    """In a tenant context."""
    CvDetails.objects.update_or_create(defaults={"data": details.model_dump()})
    return details


def header(details: Details) -> Header:
    return Header(
        name=details.name or "—",
        headline=details.headline,
        location=details.location,
        email=details.email,
        phone=details.phone,
        links=[link for link in details.links if link],
    )
