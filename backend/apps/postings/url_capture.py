"""Turning the address of a posting into a capture.

Three kinds of address, as the plan's section 3.5 sets them out:

* On an applicant-tracking system the app reads, the posting is asked for through that system's
  own API, in the source's turn, like any other request to it.
* On LinkedIn or Indeed, nothing is fetched: the person is asked to paste the text.
* Anywhere else, the page is fetched once through the guarded fetcher.

What a person captures is theirs: nothing here is written to a shared table, the board's name
included.
"""

from __future__ import annotations

from apps.postings.fetching import FetchRefused, GuardedFetcher
from apps.postings.pages import Captured, read_page
from apps.sources.breaker import Breaker, SourcePaused
from apps.sources.connectors import BOARD_SOURCES
from apps.sources.connectors.base import FormatChanged
from apps.sources.detect import BoardRef, board_from_url, is_refused_site
from apps.sources.http import PoliteClient, SourceHttpError


class CaptureFailed(Exception):
    """Nothing could be read at the address. ``reason`` is machine-readable."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def refusal(url: str) -> str | None:
    """Why an address cannot be captured at all, known before any request; or None."""
    if not url.lower().startswith("https://"):
        return "not_https"
    if is_refused_site(url):
        return "paste_only"
    board = board_from_url(url)
    if board is not None and not board.posting_id:
        return "board_not_posting"
    return None


def _from_board(ref: BoardRef, http: PoliteClient) -> Captured:
    source = BOARD_SOURCES[ref.ats_type]
    try:
        detail = Breaker(source.name, min_interval=source.min_interval, jitter=source.jitter).run(
            lambda: source.read_posting(ref.slug, ref.posting_id, http)
        )
    except SourcePaused as paused:
        raise CaptureFailed("source_paused") from paused
    except FormatChanged as changed:
        raise CaptureFailed("format_changed") from changed
    except SourceHttpError as failure:
        raise CaptureFailed("not_found" if failure.reason == "http_404" else "unreachable") from (
            failure
        )
    posting = detail.posting
    if not posting.description_text:
        raise CaptureFailed("no_text")
    return Captured(
        description_text=posting.description_text,
        title=posting.title,
        company_name=detail.company_name,
        location_text=posting.location_text,
        workplace_type=posting.workplace_type,
        employment_type=posting.employment_type,
        salary_min=posting.salary_min,
        salary_max=posting.salary_max,
        salary_currency=posting.salary_currency,
        salary_period=posting.salary_period,
        application_deadline=detail.application_deadline,
        ai_screening=detail.ai_screening,
        raw=posting.raw,
    )


def capture(url: str, http: PoliteClient, fetcher: GuardedFetcher) -> Captured:
    """Read the posting at ``url``. Makes network calls: never inside a tenant context."""
    reason = refusal(url)
    if reason is not None:
        raise CaptureFailed(reason)
    board = board_from_url(url)
    if board is not None:
        return _from_board(board, http)
    try:
        page = fetcher.get(url)
    except FetchRefused as refused:
        raise CaptureFailed(refused.reason) from refused
    captured = read_page(page.text)
    if captured is None:
        raise CaptureFailed("no_text")
    return captured
