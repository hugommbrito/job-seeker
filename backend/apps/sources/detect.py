"""Telling which applicant-tracking system an address belongs to, from the address alone.

No request is made: a company's board has a recognisable address on each of the three systems,
and so has each posting on it. Anything else is not guessed at.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import parse_qs, urlsplit

from apps.companies.models import AtsType

# A board's name as the three systems allow it. Also what keeps the name safe to put in the
# path of a request to the system's own API.
SLUG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,99}$")

_GREENHOUSE_HOSTS = frozenset({"boards.greenhouse.io", "job-boards.greenhouse.io"})
_LEVER_HOSTS = frozenset({"jobs.lever.co"})
_ASHBY_HOSTS = frozenset({"jobs.ashbyhq.com"})
# Sites with no public API that forbid automated reading: never fetched, only refused.
_REFUSED_SUFFIXES = ("linkedin.com", "indeed.com", "indeed.ca")
# The public page of a board on each system, where a person reads the jobs and what the
# company says about itself. Greenhouse's older host redirects to this one.
_BOARD_PAGES: dict[str, str] = {
    AtsType.GREENHOUSE: "https://job-boards.greenhouse.io/{slug}",
    AtsType.LEVER: "https://jobs.lever.co/{slug}",
    AtsType.ASHBY: "https://jobs.ashbyhq.com/{slug}",
}


@dataclass(frozen=True)
class BoardRef:
    ats_type: str
    slug: str
    # Set when the address is one posting's, not the whole board's.
    posting_id: str = ""


def _host(url: str) -> str:
    return (urlsplit(url).hostname or "").lower()


def is_refused_site(url: str) -> bool:
    """Whether the address is on a site whose text must be pasted instead of fetched."""
    host = _host(url)
    return any(host == suffix or host.endswith(f".{suffix}") for suffix in _REFUSED_SUFFIXES)


def board_from_url(url: str) -> BoardRef | None:
    """The board, and the posting if any, that an address on a known system names."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        return None
    host = (parts.hostname or "").lower()
    segments = [segment for segment in parts.path.split("/") if segment]

    if host in _GREENHOUSE_HOSTS:
        if segments[:2] == ["embed", "job_board"]:
            slug = (parse_qs(parts.query).get("for") or [""])[0]
            return _ref(AtsType.GREENHOUSE, slug)
        if not segments:
            return None
        posting = segments[2] if len(segments) >= 3 and segments[1] == "jobs" else ""
        return _ref(AtsType.GREENHOUSE, segments[0], posting if posting.isdigit() else "")
    if host in _LEVER_HOSTS and segments:
        return _ref(AtsType.LEVER, segments[0], segments[1] if len(segments) >= 2 else "")
    if host in _ASHBY_HOSTS and segments:
        return _ref(AtsType.ASHBY, segments[0], segments[1] if len(segments) >= 2 else "")
    return None


def board_page(ats_type: str, slug: str) -> str:
    """The address of a company's board for a person to open. Empty for a company with no
    board, and for a name that could not be a board's, so that it never builds a path."""
    template = _BOARD_PAGES.get(ats_type)
    if template is None or not SLUG.match(slug):
        return ""
    return template.format(slug=slug)


def _ref(ats_type: str, slug: str, posting_id: str = "") -> BoardRef | None:
    if not SLUG.match(slug):
        return None
    return BoardRef(ats_type, slug, posting_id[:200])
