"""Lever's Postings API: one request returns every published posting of a company.

    GET https://api.lever.co/v0/postings/{site}?mode=json

Format taken from the published documentation (github.com/lever/postings-api). It has not been
checked against a live board from here: `manage.py probe lever <site>` does that. `createdAt`
is not in the documentation; it is read when present and missed without harm when not.

A company on Lever's European instance has its board on another host, which is not handled
yet: its board answers 404 here and the run says so.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from apps.sources.connectors.base import (
    BoardReading,
    FormatChanged,
    NormalisedPosting,
    PostingDetail,
    Unparsable,
    decimal_of,
    distinct,
    instant_of,
    ordered_salary,
    text_of,
)
from apps.sources.http import PoliteClient
from apps.sources.text import html_to_text, tidy

API = "https://api.lever.co/v0/postings"

WORKPLACE = {"on-site": "onsite", "onsite": "onsite", "remote": "remote", "hybrid": "hybrid"}
# Lever's own words for the commitment are free text set by each company; these are the common
# ones. Anything else stays unknown.
EMPLOYMENT = {
    "full-time": "full_time",
    "full time": "full_time",
    "fulltime": "full_time",
    "permanent": "full_time",
    "part-time": "part_time",
    "part time": "part_time",
    "contract": "contract",
    "contractor": "contract",
    "temporary": "temporary",
    "intern": "internship",
    "internship": "internship",
}
PERIODS = ("year", "month", "week", "day", "hour")


def _period(interval: str) -> str:
    """ "per-year-salary" and the like: the unit is a word inside the value."""
    lowered = interval.lower()
    return next((period for period in PERIODS if period in lowered), "unknown")


def _description(posting: dict[str, Any]) -> str:
    """The whole posting as text: the description, each extra list, then the closing part."""
    parts = [tidy(text_of(posting.get("descriptionPlain"), 10**6))]
    for extra in posting.get("lists") or []:
        if isinstance(extra, dict):
            heading = text_of(extra.get("text"), 300)
            content = html_to_text(text_of(extra.get("content"), 10**6))
            parts.append("\n".join(part for part in (heading, content) if part))
    parts.append(tidy(text_of(posting.get("additionalPlain"), 10**6)))
    salary = tidy(text_of(posting.get("salaryDescriptionPlain"), 10**4))
    if salary:
        parts.append(salary)
    return "\n\n".join(part for part in parts if part)


def _posting(item: dict[str, Any]) -> NormalisedPosting:
    raw_categories = item.get("categories")
    categories: dict[str, Any] = raw_categories if isinstance(raw_categories, dict) else {}
    location_text = text_of(categories.get("location"), 300)
    every = categories.get("allLocations")
    places = [text_of(place, 300) for place in every] if isinstance(every, list) else []
    posting = NormalisedPosting(
        source_id=str(item["id"]),
        title=text_of(item.get("text"), 300),
        url=text_of(item.get("hostedUrl"), 2000),
        apply_url=text_of(item.get("applyUrl"), 2000),
        location_text=location_text,
        locations=distinct([location_text, *places]),
        country=text_of(item.get("country"), 100),
        workplace_type=WORKPLACE.get(text_of(item.get("workplaceType"), 20).lower(), "unknown"),
        employment_type=EMPLOYMENT.get(
            text_of(categories.get("commitment"), 50).lower(), "unknown"
        ),
        description_text=_description(item),
        published_at=instant_of(item.get("createdAt")),
        raw=item,
    )
    salary = item.get("salaryRange")
    if isinstance(salary, dict):
        low, high = ordered_salary(decimal_of(salary.get("min")), decimal_of(salary.get("max")))
        if low is not None or high is not None:
            posting.salary_min, posting.salary_max = low, high
            currency = text_of(salary.get("currency"), 3).upper()
            posting.salary_currency = currency if len(currency) == 3 and currency.isalpha() else ""
            posting.salary_period = _period(text_of(salary.get("interval"), 50))
    return posting


class Lever:
    name = "lever"
    min_interval = timedelta(seconds=2)
    jitter = timedelta(seconds=3)
    refresh_every = timedelta(hours=6)

    def board_url(self, slug: str) -> str:
        return f"{API}/{slug}"

    def read_board(self, slug: str, http: PoliteClient) -> BoardReading:
        payload = http.get_json(self.board_url(slug), {"mode": "json"})
        if not isinstance(payload, list):
            raise FormatChanged("not a list of postings")
        reading = BoardReading()
        for item in payload:
            if not isinstance(item, dict) or item.get("id") in (None, ""):
                reading.unparsable.append(Unparsable("", "", "no id"))
                continue
            posting = _posting(item)
            if not posting.title:
                reading.unparsable.append(Unparsable(posting.source_id, posting.url, "no title"))
                continue
            reading.postings.append(posting)
        return reading

    def read_posting(self, slug: str, posting_id: str, http: PoliteClient) -> PostingDetail:
        item = http.get_json(f"{API}/{slug}/{posting_id}", {"mode": "json"})
        if not isinstance(item, dict) or item.get("id") in (None, ""):
            raise FormatChanged("no posting")
        return PostingDetail(posting=_posting(item))
