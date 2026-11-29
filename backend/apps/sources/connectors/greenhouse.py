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
from datetime import timedelta
from typing import Any

from apps.sources.connectors.base import (
    BoardReading,
    FormatChanged,
    NormalisedPosting,
    Unparsable,
    distinct,
    instant_of,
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
