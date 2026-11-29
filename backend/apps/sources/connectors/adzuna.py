"""Adzuna's job search API: an aggregator, asked a question, answering a page at a time.

    GET https://api.adzuna.com/v1/api/jobs/{country}/search/{page}
        ?app_id=...&app_key=...&what=...&where=...&results_per_page=50&sort_by=date

Format taken from the published documentation (developer.adzuna.com/docs/search). It needs a
registered key, so it has not been checked against the live API from here.

Four things about this source, each from its documentation or its terms:

* The description is a snippet. A posting from here can be found and filtered, never judged.
* `salary_is_predicted` marks a salary that is Adzuna's estimate, not the employer's statement.
  An estimate is not a fact about the posting, so it is never stored as its salary.
* The key travels in the query string, which is why errors from the HTTP client never carry one.
* Adzuna's terms ask that each advert shown be labelled "Adzuna" with a link to its site.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import Any

from django.conf import settings

from apps.sources.connectors.base import (
    FormatChanged,
    NormalisedPosting,
    Unparsable,
    decimal_of,
    instant_of,
    ordered_salary,
    text_of,
)
from apps.sources.http import PoliteClient
from apps.sources.text import html_to_text

API = "https://api.adzuna.com/v1/api/jobs"
RESULTS_PER_PAGE = 50
# Salaries are a year's pay in the country's own currency.
CURRENCIES = {"ca": "CAD", "us": "USD", "gb": "GBP"}


@dataclass(frozen=True)
class SearchQuery:
    what: str
    where: str = ""
    max_days_old: int = 14


@dataclass
class SearchPage:
    postings: list[NormalisedPosting] = field(default_factory=list)
    # The name each posting's employer goes by, in the same order as ``postings``.
    companies: list[str] = field(default_factory=list)
    unparsable: list[Unparsable] = field(default_factory=list)
    # Whether the source says there is more after this page.
    more: bool = False


def _secret(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if value:
        return value
    path = os.environ.get(f"{name}_FILE", "").strip()
    if path:
        try:
            return Path(path).read_text(encoding="utf-8").strip()
        except OSError:
            return ""
    return ""


def credentials() -> tuple[str, str] | None:
    """The application's id and key, read when a search is made; None when either is missing."""
    app_id, app_key = settings.ADZUNA_APP_ID, _secret("ADZUNA_APP_KEY")
    return (app_id, app_key) if app_id and app_key else None


def _employment(result: dict[str, Any]) -> str:
    time, kind = result.get("contract_time"), result.get("contract_type")
    if kind == "contract":
        return "contract"
    return {"full_time": "full_time", "part_time": "part_time"}.get(str(time), "unknown")


def _stated(value: object) -> bool:
    """Whether ``salary_is_predicted`` says the salary is the employer's own: "0", 0 or False."""
    return value in ("0", 0, False)


def _posting(result: dict[str, Any], country: str) -> tuple[NormalisedPosting, str]:
    location = result.get("location")
    place: dict[str, Any] = location if isinstance(location, dict) else {}
    raw_area = place.get("area")
    area = [text_of(part, 100) for part in raw_area] if isinstance(raw_area, list) else []
    company = result.get("company")
    employer = text_of(company.get("display_name") if isinstance(company, dict) else None, 200)
    location_text = text_of(place.get("display_name"), 300)
    posting = NormalisedPosting(
        source_id=str(result["id"]),
        # Matched words arrive wrapped in <strong>; the title and the snippet are text.
        title=html_to_text(text_of(result.get("title"), 1000))[:300],
        url=text_of(result.get("redirect_url"), 2000),
        location_text=location_text,
        locations=[location_text] if location_text else [],
        # The area runs from the country down; only a list that reaches a town names one.
        country=area[0] if area else "",
        region=area[1] if len(area) > 1 else "",
        city=area[-1] if len(area) > 2 else "",
        employment_type=_employment(result),
        description_text=html_to_text(text_of(result.get("description"), 10**5)),
        published_at=instant_of(result.get("created")),
        raw=result,
    )
    if _stated(result.get("salary_is_predicted")):
        low, high = ordered_salary(
            decimal_of(result.get("salary_min")), decimal_of(result.get("salary_max"))
        )
        if low is not None or high is not None:
            posting.salary_min, posting.salary_max = low, high
            posting.salary_currency = CURRENCIES.get(country, "")
            posting.salary_period = "year"
    return posting, employer


class Adzuna:
    name = "adzuna"
    min_interval = timedelta(seconds=3)
    jitter = timedelta(seconds=3)
    # How long a saved search waits before it is asked again.
    refresh_every = timedelta(hours=24)

    def search(self, query: SearchQuery, page: int, http: PoliteClient) -> SearchPage:
        """One page of results, newest first. Raises ``FormatChanged`` or a ``SourceHttpError``."""
        keys = credentials()
        if keys is None:
            raise RuntimeError("Adzuna is not configured")
        country = settings.ADZUNA_COUNTRY
        params = {
            "app_id": keys[0],
            "app_key": keys[1],
            "results_per_page": str(RESULTS_PER_PAGE),
            "what": query.what,
            "max_days_old": str(query.max_days_old),
            "sort_by": "date",
            "content-type": "application/json",
        }
        if query.where:
            params["where"] = query.where
        payload = http.get_json(f"{API}/{country}/search/{page}", params)
        results = payload.get("results") if isinstance(payload, dict) else None
        if not isinstance(results, list):
            raise FormatChanged("no results list")
        found = SearchPage(more=len(results) >= RESULTS_PER_PAGE)
        for result in results:
            if not isinstance(result, dict) or result.get("id") in (None, ""):
                found.unparsable.append(Unparsable("", "", "no id"))
                continue
            posting, employer = _posting(result, country)
            if not posting.title:
                found.unparsable.append(Unparsable(posting.source_id, posting.url, "no title"))
                continue
            found.postings.append(posting)
            found.companies.append(employer)
        return found
