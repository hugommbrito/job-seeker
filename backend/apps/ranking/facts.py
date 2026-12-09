"""What is known about a posting when it is filtered and scored, gathered in one place.

Each fact carries nothing when it is not known. Structured fields from the source come first;
where a source is silent, a rule may read the fact from the posting's own words; a later stage
adds what the model extracted. Whatever fills a fact, the filters see the same shape.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from apps.geo.distance import Point
from apps.postings.models import JobPosting, SalaryOrigin
from apps.ranking import rules

# What a year of each period is, for comparing a posting's pay with a floor stated otherwise.
PERIODS_PER_YEAR = {
    "year": Decimal(1),
    "month": Decimal(12),
    "week": Decimal(52),
    "day": Decimal(260),
    "hour": Decimal(2080),
}


@dataclass(frozen=True)
class Salary:
    low: Decimal | None
    high: Decimal | None
    currency: str
    period: str
    origin: str

    def yearly(self) -> tuple[Decimal | None, Decimal | None] | None:
        """The range as a year's pay, or None when its period is not known."""
        factor = PERIODS_PER_YEAR.get(self.period)
        if factor is None:
            return None
        return (
            self.low * factor if self.low is not None else None,
            self.high * factor if self.high is not None else None,
        )


@dataclass
class PostingFacts:
    posting_id: int
    company_id: int | None
    title: str
    # The employer as the source names it: all there is when the catalog has no such company.
    company_name: str = ""
    workplace_type: str = "unknown"
    employment_type: str = "unknown"
    # Every place the posting names: its location, its other locations, its city.
    places: list[str] = field(default_factory=list)
    # A level the title names outright, or None.
    seniority: str | None = None
    salary: Salary | None = None
    # Where the work is done, when an office could be told for certain.
    office: Point | None = None
    # Days a week on site, when the posting states them.
    days_on_site: float | None = None
    # The most experience the posting accepts, in years, when its reading found it stated.
    years_max: float | None = None
    is_snippet: bool = False


def facts_of(posting: JobPosting, default_currency: str = "") -> PostingFacts:
    """The facts a posting's own fields and words give, with no model involved."""
    places = [place for place in (posting.location_text, *posting.locations, posting.city) if place]
    salary: Salary | None = None
    if posting.salary_origin != SalaryOrigin.NONE and (
        posting.salary_min is not None or posting.salary_max is not None
    ):
        salary = Salary(
            posting.salary_min,
            posting.salary_max,
            posting.salary_currency,
            posting.salary_period,
            posting.salary_origin,
        )
    elif not posting.description_is_snippet:
        # Structured beats text: the words are read only where the source stated no salary.
        read = rules.salary_from_text(posting.description_text)
        if read is not None:
            salary = Salary(
                read.low, read.high, read.currency or default_currency, read.period, "text"
            )
    return PostingFacts(
        posting_id=posting.pk,
        company_id=posting.company_id,
        title=posting.title,
        company_name=posting.company_name,
        workplace_type=posting.workplace_type,
        employment_type=posting.employment_type,
        places=list(dict.fromkeys(places)),
        seniority=rules.seniority_from_title(posting.title),
        salary=salary,
        is_snippet=posting.description_is_snippet,
    )
