"""Greenhouse's Job Board API: one request returns every open posting of a board.

    GET https://boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true

Format checked against the published documentation (docs.greenhouse.io/job-board.html) and,
per the implementation plan, against live boards on 2026-11-21.

Three things about this source:

* `content` arrives entity-escaped, so it is decoded before its tags are stripped.
* Nothing says where the work is done except the location's own words. "Remote" or "Hybrid"
  there is taken at its word; anything else is unknown, never assumed to be on site.
* Pay ranges and the AI-screening disclaimer are not in this answer. They come from one more
  request per posting (`.../jobs/{id}?pay_transparency=true`), which is made later and only
  for postings that passed the filters.
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from decimal import Decimal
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
from apps.sources.text import html_to_text

API = "https://boards-api.greenhouse.io/v1/boards"

_REMOTE = re.compile(r"\bremote\b", re.IGNORECASE)
_HYBRID = re.compile(r"\bhybrid\b", re.IGNORECASE)


def workplace_from_location(location: str) -> str:
    """Only what the words say. Both words together read as hybrid: some days are on site."""
    if _HYBRID.search(location):
        return "hybrid"
    if _REMOTE.search(location):
        return "remote"
    return "unknown"


def _posting(job: dict[str, Any]) -> NormalisedPosting:
    location = job.get("location")
    location_text = text_of(location.get("name") if isinstance(location, dict) else None, 300)
    offices = [office for office in job.get("offices") or [] if isinstance(office, dict)]
    office_places = [
        text_of(office.get("location") or office.get("name"), 300) for office in offices
    ]
    return NormalisedPosting(
        source_id=str(job["id"]),
        title=text_of(job.get("title"), 300),
        url=text_of(job.get("absolute_url"), 2000),
        location_text=location_text,
        locations=distinct([location_text, *office_places]),
        workplace_type=workplace_from_location(location_text),
        description_text=html_to_text(text_of(job.get("content"), 10**6), escaped=True),
        language=text_of(job.get("language"), 8).lower(),
        published_at=instant_of(job.get("first_published")),
        source_updated_at=instant_of(job.get("updated_at")),
        raw=job,
    )


class Greenhouse:
    name = "greenhouse"
    min_interval = timedelta(seconds=2)
    jitter = timedelta(seconds=3)
    refresh_every = timedelta(hours=6)

    def board_url(self, slug: str) -> str:
        return f"{API}/{slug}/jobs"

    def read_board(self, slug: str, http: PoliteClient) -> BoardReading:
        payload = http.get_json(self.board_url(slug), {"content": "true"})
        jobs = payload.get("jobs") if isinstance(payload, dict) else None
        if not isinstance(jobs, list):
            raise FormatChanged("no jobs list")
        reading = BoardReading()
        for job in jobs:
            if not isinstance(job, dict) or job.get("id") in (None, ""):
                reading.unparsable.append(Unparsable("", "", "no id"))
                continue
            posting = _posting(job)
            if not posting.title:
                reading.unparsable.append(Unparsable(posting.source_id, posting.url, "no title"))
                continue
            reading.postings.append(posting)
        return reading

    def read_posting(self, slug: str, posting_id: str, http: PoliteClient) -> PostingDetail:
        job = http.get_json(f"{API}/{slug}/jobs/{posting_id}", {"pay_transparency": "true"})
        if not isinstance(job, dict) or job.get("id") in (None, ""):
            raise FormatChanged("no posting")
        posting = _posting(job)
        _pay(posting, job.get("pay_input_ranges"))
        deadline = text_of(job.get("application_deadline"), 40)[:10]
        try:
            closes = date.fromisoformat(deadline) if deadline else None
        except ValueError:
            closes = None
        disclosed = job.get("include_ai_disclaimer") is True and bool(job.get("ai_disclaimer"))
        return PostingDetail(
            posting=posting,
            company_name=text_of(job.get("company_name"), 200),
            application_deadline=closes,
            ai_screening="yes" if disclosed else "unknown",
        )


# A range of this size or more can only be a year's pay; the source does not say the period.
_ANNUAL_FROM = Decimal(10_000)


def _pay(posting: NormalisedPosting, ranges: object) -> None:
    """The posting's pay range, when the source states exactly one.

    Several ranges are for several places or levels, and choosing one would be a guess: the
    text, which names them, is left to say which applies.
    """
    stated = (
        [entry for entry in ranges if isinstance(entry, dict)] if isinstance(ranges, list) else []
    )
    if len(stated) != 1:
        return
    cents = [decimal_of(stated[0].get(name)) for name in ("min_cents", "max_cents")]
    low, high = ordered_salary(*(None if value is None else value / 100 for value in cents))
    if low is None and high is None:
        return
    posting.salary_min, posting.salary_max = low, high
    currency = text_of(stated[0].get("currency_type"), 3).upper()
    posting.salary_currency = currency if len(currency) == 3 and currency.isalpha() else ""
    smallest = low if low is not None else high
    posting.salary_period = (
        "year" if smallest is not None and smallest >= _ANNUAL_FROM else "unknown"
    )
