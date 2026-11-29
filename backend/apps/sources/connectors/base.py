"""What every source of postings looks like to the rest of the app.

Ported from the rental monitor's `sources/source.interface.ts`. An applicant-tracking system's
board is that project's "building": a container read whole, on a required interval, whose
answer is the complete list of what is open. The paginated kind (an aggregator's search) is a
second interface, added with its first implementation.

Two things are kept from there on purpose. What a source returned and could not be understood
is listed, never dropped (project rule 2). And how often a board is read again is a required
attribute, not an optional one: a source added without deciding that would be read on every
cycle, forever, while the log looked healthy.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any, Protocol

from apps.sources.http import PoliteClient


@dataclass
class NormalisedPosting:
    """One posting in the catalog's own terms. Empty means the source did not say."""

    source_id: str
    title: str
    url: str = ""
    apply_url: str = ""
    location_text: str = ""
    locations: list[str] = field(default_factory=list)
    city: str = ""
    region: str = ""
    country: str = ""
    workplace_type: str = "unknown"
    employment_type: str = "unknown"
    description_text: str = ""
    language: str = ""
    salary_min: Decimal | None = None
    salary_max: Decimal | None = None
    salary_currency: str = ""
    salary_period: str = "unknown"
    published_at: datetime | None = None
    source_updated_at: datetime | None = None
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def has_salary(self) -> bool:
        return self.salary_min is not None or self.salary_max is not None


@dataclass(frozen=True)
class Unparsable:
    """An entry the source returned that could not be made into a posting."""

    source_id: str
    url: str
    reason: str


@dataclass
class BoardReading:
    postings: list[NormalisedPosting] = field(default_factory=list)
    unparsable: list[Unparsable] = field(default_factory=list)


@dataclass
class PostingDetail:
    """One posting asked for by itself, with what only that request tells."""

    posting: NormalisedPosting
    company_name: str = ""
    application_deadline: date | None = None
    # "yes" when the source itself carries the employer's notice that AI is used in screening.
    # Its absence is not a "no": the notice may simply be in the text.
    ai_screening: str = "unknown"


class FormatChanged(Exception):
    """The source answered, but not in its documented shape. ``detail`` names what was off."""

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


class BoardSource(Protocol):
    """A source whose unit is one company's board, read whole in one request."""

    name: str
    # The floor between two requests to this source, and the random extra added to it.
    min_interval: timedelta
    jitter: timedelta
    # How long a board may go unread before it is due again.
    refresh_every: timedelta

    def read_board(self, slug: str, http: PoliteClient) -> BoardReading:
        """Every open posting of the board. Raises ``FormatChanged`` or a ``SourceHttpError``."""
        ...

    def read_posting(self, slug: str, posting_id: str, http: PoliteClient) -> PostingDetail:
        """One posting of the board, by the id in its address. Raises like ``read_board``."""
        ...


# --- Helpers the connectors share


def text_of(value: object, limit: int) -> str:
    """A string field as text of at most ``limit`` characters; anything else is empty."""
    return value.strip()[:limit] if isinstance(value, str) else ""


def decimal_of(value: object) -> Decimal | None:
    """A number as an amount in cents' precision, or None when it is not a usable amount."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        amount = Decimal(str(value)).quantize(Decimal("0.01"))
    except InvalidOperation:
        return None
    return amount if amount.is_finite() and 0 <= amount < Decimal("1e10") else None


def instant_of(value: object) -> datetime | None:
    """An ISO 8601 string, or milliseconds since the epoch, as an aware datetime."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(value / 1000, tz=UTC)
        except OverflowError, OSError, ValueError:
            return None
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def ordered_salary(
    low: Decimal | None, high: Decimal | None
) -> tuple[Decimal | None, Decimal | None]:
    return (high, low) if low is not None and high is not None and low > high else (low, high)


def distinct(values: list[str]) -> list[str]:
    """The values that are not empty, each once whatever its capitals, in order."""
    seen: set[str] = set()
    kept = []
    for value in values:
        if value and value.casefold() not in seen:
            seen.add(value.casefold())
            kept.append(value)
    return kept
