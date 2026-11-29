"""Ashby's public job posting API: one request returns every posting of a job board.

    GET https://api.ashbyhq.com/posting-api/job-board/{name}?includeCompensation=true

Format checked against the published documentation
(developers.ashbyhq.com/docs/public-job-posting-api) and, per the implementation plan, against
live boards on 2026-11-21.

Three things about this source:

* A posting's `id` is not in the documentation, though boards send one. Without it the id is
  the last part of the posting's own address, which is the same value.
* A posting with `isListed` false is reachable only by its direct link. The company chose not
  to list it, so it is not collected, and it is counted as such.
* `compensation` can be empty when the description states a range. Structured fields win when
  present; the text is read for a range later, by rules.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any
from urllib.parse import urlsplit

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
from apps.sources.http import PoliteClient, SourceHttpError
from apps.sources.text import html_to_text, tidy

API = "https://api.ashbyhq.com/posting-api/job-board"

WORKPLACE = {"onsite": "onsite", "remote": "remote", "hybrid": "hybrid"}
EMPLOYMENT = {
    "fulltime": "full_time",
    "parttime": "part_time",
    "intern": "internship",
    "contract": "contract",
    "temporary": "temporary",
}
PERIODS = ("year", "month", "week", "day", "hour")


def _period(interval: str) -> str:
    """ "1 YEAR", "1 HOUR": the unit is the word after the count."""
    lowered = interval.lower()
    return next((period for period in PERIODS if period in lowered), "unknown")


def _source_id(job: dict[str, Any]) -> str:
    stated = job.get("id")
    if isinstance(stated, str) and stated:
        return stated[:200]
    path = urlsplit(text_of(job.get("jobUrl"), 2000)).path.rstrip("/")
    return path.rsplit("/", 1)[-1][:200] if "/" in path else ""


def _salary(posting: NormalisedPosting, compensation: object) -> None:
    if not isinstance(compensation, dict):
        return
    for component in compensation.get("summaryComponents") or []:
        # Equity and bonuses are not a salary; a range of them must not be read as one.
        if not isinstance(component, dict) or component.get("compensationType") != "Salary":
            continue
        low, high = ordered_salary(
            decimal_of(component.get("minValue")), decimal_of(component.get("maxValue"))
        )
        if low is None and high is None:
            continue
        posting.salary_min, posting.salary_max = low, high
        currency = text_of(component.get("currencyCode"), 3).upper()
        posting.salary_currency = currency if len(currency) == 3 and currency.isalpha() else ""
        posting.salary_period = _period(text_of(component.get("interval"), 50))
        return


def _posting(job: dict[str, Any], source_id: str) -> NormalisedPosting:
    location_text = text_of(job.get("location"), 300)
    secondary = [
        text_of(place.get("location"), 300)
        for place in job.get("secondaryLocations") or []
        if isinstance(place, dict)
    ]
    address = job.get("address")
    raw_postal = address.get("postalAddress") if isinstance(address, dict) else None
    postal: dict[str, Any] = raw_postal if isinstance(raw_postal, dict) else {}
    plain = tidy(text_of(job.get("descriptionPlain"), 10**6))
    posting = NormalisedPosting(
        source_id=source_id,
        title=text_of(job.get("title"), 300),
        url=text_of(job.get("jobUrl"), 2000),
        apply_url=text_of(job.get("applyUrl"), 2000),
        location_text=location_text,
        locations=distinct([location_text, *secondary]),
        city=text_of(postal.get("addressLocality"), 100),
        region=text_of(postal.get("addressRegion"), 100),
        country=text_of(postal.get("addressCountry"), 100),
        workplace_type=WORKPLACE.get(text_of(job.get("workplaceType"), 20).lower(), "unknown"),
        employment_type=EMPLOYMENT.get(text_of(job.get("employmentType"), 20).lower(), "unknown"),
        description_text=plain or html_to_text(text_of(job.get("descriptionHtml"), 10**6)),
        published_at=instant_of(job.get("publishedAt")),
        raw=job,
    )
    _salary(posting, job.get("compensation"))
    return posting


class Ashby:
    name = "ashby"
    min_interval = timedelta(seconds=2)
    jitter = timedelta(seconds=3)
    refresh_every = timedelta(hours=6)

    def board_url(self, slug: str) -> str:
        return f"{API}/{slug}"

    def read_board(self, slug: str, http: PoliteClient) -> BoardReading:
        payload = http.get_json(self.board_url(slug), {"includeCompensation": "true"})
        jobs = payload.get("jobs") if isinstance(payload, dict) else None
        if not isinstance(jobs, list):
            raise FormatChanged("no jobs list")
        reading = BoardReading()
        for job in jobs:
            source_id = _source_id(job) if isinstance(job, dict) else ""
            if not source_id:
                reading.unparsable.append(Unparsable("", "", "no id"))
                continue
            posting = _posting(job, source_id)
            if job.get("isListed") is False:
                reading.unparsable.append(Unparsable(source_id, posting.url, "not listed"))
                continue
            if not posting.title:
                reading.unparsable.append(Unparsable(source_id, posting.url, "no title"))
                continue
            reading.postings.append(posting)
        return reading

    def read_posting(self, slug: str, posting_id: str, http: PoliteClient) -> PostingDetail:
        # This source has no address for one posting: the board is read and the posting found.
        for posting in self.read_board(slug, http).postings:
            if posting.source_id == posting_id:
                return PostingDetail(posting=posting)
        raise SourceHttpError("http_404", self.board_url(slug))
