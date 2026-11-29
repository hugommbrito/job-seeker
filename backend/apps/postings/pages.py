"""Reading a posting out of a web page.

Many careers pages describe their posting to search engines in a block of structured data
(schema.org's `JobPosting`). When a page has one, its fields are the source's own statement and
are taken as such. When it has none, the page's text is all there is, and the fields are left
for the model and the person. Either way the text is untrusted and is only ever text.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from html.parser import HTMLParser
from typing import Any

from apps.sources.connectors.base import decimal_of, ordered_salary, text_of
from apps.sources.text import html_to_text

# Less text than this is a page that draws itself with scripts: there is nothing to read.
MIN_PAGE_TEXT = 200

_EMPLOYMENT = {
    "FULL_TIME": "full_time",
    "PART_TIME": "part_time",
    "CONTRACTOR": "contract",
    "TEMPORARY": "temporary",
    "INTERN": "internship",
}
_PERIODS = {"YEAR": "year", "MONTH": "month", "WEEK": "week", "DAY": "day", "HOUR": "hour"}


@dataclass
class Captured:
    """What was read at an address, in the terms of a capture. Empty means it was not stated."""

    description_text: str
    title: str = ""
    company_name: str = ""
    location_text: str = ""
    workplace_type: str = "unknown"
    employment_type: str = "unknown"
    salary_min: Decimal | None = None
    salary_max: Decimal | None = None
    salary_currency: str = ""
    salary_period: str = "unknown"
    application_deadline: date | None = None
    ai_screening: str = "unknown"
    raw: dict[str, Any] = field(default_factory=dict)


class _Scripts(HTMLParser):
    """Collects the page's title and its blocks of structured data."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title = ""
        self.blocks: list[str] = []
        self._in: str | None = None
        self._buffer: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "title" and not self.title:
            self._in = "title"
        elif tag == "script" and (dict(attrs).get("type") or "").lower() == "application/ld+json":
            self._in = "data"
        self._buffer = []

    def handle_endtag(self, tag: str) -> None:
        if self._in == "title" and tag == "title":
            self.title = " ".join("".join(self._buffer).split())
        elif self._in == "data" and tag == "script":
            self.blocks.append("".join(self._buffer))
        if tag in ("title", "script"):
            self._in = None

    def handle_data(self, data: str) -> None:
        if self._in:
            self._buffer.append(data)


def _job_postings(node: Any) -> list[dict[str, Any]]:
    """Every `JobPosting` in a block of structured data, wherever it is nested."""
    if isinstance(node, list):
        return [found for item in node for found in _job_postings(item)]
    if not isinstance(node, dict):
        return []
    kinds = node.get("@type")
    kinds = kinds if isinstance(kinds, list) else [kinds]
    found = [node] if "JobPosting" in kinds else []
    return found + _job_postings(node.get("@graph"))


def _named(value: Any) -> str:
    """A field that may be a name or an object with one."""
    if isinstance(value, dict):
        return text_of(value.get("name"), 200)
    return text_of(value, 200)


def _location(place: Any) -> str:
    place = place[0] if isinstance(place, list) and place else place
    address = place.get("address") if isinstance(place, dict) else None
    if isinstance(address, str):
        return address.strip()[:200]
    if not isinstance(address, dict):
        return ""
    parts = [
        text_of(address.get("streetAddress"), 150),
        text_of(address.get("addressLocality"), 100),
        text_of(address.get("addressRegion"), 100),
        _named(address.get("addressCountry")),
    ]
    return ", ".join(part for part in parts if part)[:200]


def _salary(captured: Captured, base: Any) -> None:
    if not isinstance(base, dict):
        return
    value = base.get("value")
    amounts = value if isinstance(value, dict) else {"value": value}
    low = decimal_of(amounts.get("minValue", amounts.get("value")))
    high = decimal_of(amounts.get("maxValue", amounts.get("value")))
    low, high = ordered_salary(low, high)
    if low is None and high is None:
        return
    captured.salary_min, captured.salary_max = low, high
    currency = text_of(base.get("currency"), 3).upper()
    captured.salary_currency = currency if len(currency) == 3 and currency.isalpha() else ""
    captured.salary_period = _PERIODS.get(text_of(amounts.get("unitText"), 10).upper(), "unknown")


def _deadline(value: Any) -> date | None:
    try:
        return date.fromisoformat(text_of(value, 40)[:10])
    except ValueError:
        return None


def from_structured_data(posting: dict[str, Any]) -> Captured:
    description = text_of(posting.get("description"), 10**6)
    # Some sites escape the description's markup, some do not; an escaped one has no tags.
    escaped = "<" not in description and "&lt;" in description
    kinds = posting.get("employmentType")
    kind = kinds[0] if isinstance(kinds, list) and kinds else kinds
    captured = Captured(
        description_text=html_to_text(description, escaped=escaped),
        title=text_of(posting.get("title"), 300),
        company_name=_named(posting.get("hiringOrganization")),
        location_text=_location(posting.get("jobLocation")),
        # The only workplace the vocabulary can state. Its absence says nothing.
        workplace_type=(
            "remote" if text_of(posting.get("jobLocationType"), 20).upper() == "TELECOMMUTE"
            else "unknown"
        ),
        employment_type=_EMPLOYMENT.get(text_of(kind, 20).upper(), "unknown"),
        application_deadline=_deadline(posting.get("validThrough")),
        raw={"structured_data": posting},
    )  # fmt: skip
    _salary(captured, posting.get("baseSalary"))
    return captured


_WHITESPACE = re.compile(r"\s+")


def read_page(html: str) -> Captured | None:
    """The posting on a page, or None when the page has nothing a person could read."""
    scripts = _Scripts()
    scripts.feed(html)
    scripts.close()
    for block in scripts.blocks:
        try:
            data = json.loads(block)
        except ValueError:
            continue
        postings = _job_postings(data)
        if postings and text_of(postings[0].get("description"), 10**6):
            return from_structured_data(postings[0])
    text = html_to_text(html)
    if len(_WHITESPACE.sub("", text)) < MIN_PAGE_TEXT:
        return None
    return Captured(description_text=text, title=scripts.title[:300])
