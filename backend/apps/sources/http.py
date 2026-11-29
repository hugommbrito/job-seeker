"""Polite HTTP for the sources: one way to ask, and one way to be told no.

Ported from the rental monitor's `seed/http.ts`, with its reasons:

* Every request names the app (project rule 7), so a source that minds can say so to someone.
* A request is given up after thirty seconds. Without a limit one hung response holds a worker
  for minutes and looks like nothing at all.
* A server error or a network failure is tried again, twice, a little later each time.
* A 429 or a 403 is never tried again. Asking a second time, a second after being told to slow
  down, is what turns throttling into a ban; the caller's breaker pauses the source instead.

What is added here: an error never carries the query string, because some sources take their
key there, and a redirect is an error, because a documented API that starts redirecting has
changed and following it would hide that.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping
from typing import Any
from urllib.parse import urlsplit

import httpx2
from django.conf import settings

TIMEOUT_SECONDS = 30.0
ATTEMPTS = 3
BASE_BACKOFF_SECONDS = 1.0
# A board with every description on it runs to a few megabytes. Past this it is not a board.
MAX_BYTES = 30 * 1024 * 1024


def redacted(url: str) -> str:
    """The address without its query string or credentials: safe to log or to store."""
    parts = urlsplit(url)
    host = parts.hostname or ""
    port = f":{parts.port}" if parts.port else ""
    return f"{parts.scheme}://{host}{port}{parts.path}"


class SourceHttpError(Exception):
    """A request to a source failed. ``reason`` is machine-readable and safe to store."""

    def __init__(self, reason: str, url: str) -> None:
        super().__init__(f"{reason} from {redacted(url)}")
        self.reason = reason


class RateLimited(SourceHttpError):
    """The source said to stop: 429 or 403. Never retried."""

    def __init__(self, status: int, url: str) -> None:
        super().__init__(f"http_{status}", url)
        self.status = status


class PoliteClient:
    """GET with a name, a time limit, patience for a failing server and none for a refusal."""

    def __init__(
        self,
        transport: httpx2.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._sleep = sleep
        self._http = httpx2.Client(
            transport=transport,
            timeout=TIMEOUT_SECONDS,
            follow_redirects=False,
            headers={"User-Agent": settings.HTTP_USER_AGENT, "Accept": "application/json"},
        )

    def close(self) -> None:
        self._http.close()

    def get_json(
        self,
        url: str,
        params: Mapping[str, str] | None = None,
        *,
        timeout: float | None = None,
    ) -> Any:
        """The decoded JSON body, or ``SourceHttpError`` (``RateLimited`` for 429 and 403).

        ``timeout`` is for the rare request that is slow by nature: a map query that runs for
        minutes on the server before it answers. Everything else keeps the default.
        """
        last = "unreachable"
        for attempt in range(ATTEMPTS):
            if attempt:
                self._sleep(BASE_BACKOFF_SECONDS * 2 ** (attempt - 1))
            try:
                response = self._http.get(url, params=params, timeout=timeout or TIMEOUT_SECONDS)
            except httpx2.TimeoutException:
                # Our side giving up, not the source refusing: retried like any failure.
                last = "timeout"
                continue
            except httpx2.HTTPError as error:
                last = type(error).__name__
                continue
            status = response.status_code
            if status in (429, 403):
                raise RateLimited(status, url)
            if status >= 500:
                last = f"http_{status}"
                continue
            if status != 200:
                raise SourceHttpError(f"http_{status}", url)
            if len(response.content) > MAX_BYTES:
                raise SourceHttpError("too_large", url)
            try:
                return response.json()
            except ValueError as error:
                raise SourceHttpError("not_json", url) from error
        raise SourceHttpError(last, url)
