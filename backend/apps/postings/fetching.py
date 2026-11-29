"""Fetching a page at an address a person typed, without becoming a way into the network.

The address is untrusted (project rule 6), and the worker sits on a network with a database, a
broker and a model gateway on it. So every request this module makes is to an address it has
itself resolved and found to be public, and the connection goes to that very address, not to
the name again: a name that answers "public" when checked and "internal" when connected to is
the oldest trick against this kind of feature. A redirect is a new address and is checked the
same way, every time.

It asks once and takes no for an answer (rule 7): no retry, no login, no way round a refusal.
Sites that forbid automated reading are refused by name before any request.
"""

from __future__ import annotations

import ipaddress
import socket
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

import httpx2
from django.conf import settings

from apps.sources.detect import is_refused_site

TIMEOUT_SECONDS = 15.0
MAX_REDIRECTS = 3
# A posting's page is some hundreds of kilobytes. Past this it is something else.
MAX_BYTES = 3 * 1024 * 1024
_TEXT_TYPES = ("text/html", "application/xhtml+xml", "text/plain")

Resolver = Callable[[str], list[str]]


class FetchRefused(Exception):
    """The page was not fetched, or its answer not kept. ``reason`` is machine-readable."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class Page:
    # The address that answered, after redirects.
    url: str
    text: str


def resolve(host: str) -> list[str]:
    """Every address the name resolves to."""
    try:
        found = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError) as error:
        raise FetchRefused("unresolvable") from error
    return list(dict.fromkeys(str(entry[4][0]) for entry in found))


def is_public(address: str) -> bool:
    """Whether an address is one on the open internet, and nothing nearer."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        # "::ffff:10.0.0.1" is the private address in other clothes.
        ip = ip.ipv4_mapped
    return ip.is_global and not ip.is_multicast


def _checked(url: str, resolver: Resolver) -> tuple[str, str]:
    """The host and the one address to connect to, for an address that may be fetched."""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or not host:
        raise FetchRefused("not_https")
    if parts.username or parts.password:
        raise FetchRefused("not_https")
    try:
        port = parts.port
    except ValueError as error:
        raise FetchRefused("not_https") from error
    if port not in (None, 443):
        raise FetchRefused("not_https")
    if is_refused_site(url):
        raise FetchRefused("paste_only")
    addresses = resolver(host)
    # All of them: a name that also resolves to an internal address is not trusted for any.
    if not addresses or not all(is_public(address) for address in addresses):
        raise FetchRefused("not_public")
    return host, addresses[0]


class GuardedFetcher:
    def __init__(
        self, transport: httpx2.BaseTransport | None = None, resolver: Resolver = resolve
    ) -> None:
        self._resolver = resolver
        self._http = httpx2.Client(
            transport=transport,
            timeout=TIMEOUT_SECONDS,
            follow_redirects=False,
            headers={"User-Agent": settings.HTTP_USER_AGENT, "Accept": "text/html,text/plain"},
        )

    def close(self) -> None:
        self._http.close()

    def _ask(self, url: str) -> tuple[int, str, str, bytes]:
        host, address = _checked(url, self._resolver)
        parts = urlsplit(url)
        literal = f"[{address}]" if ":" in address else address
        target = f"https://{literal}{parts.path or '/'}"
        if parts.query:
            target += f"?{parts.query}"
        try:
            # To the address that was checked, presenting the name it was checked for: the
            # certificate is still verified against the name.
            with self._http.stream(
                "GET", target, headers={"Host": host}, extensions={"sni_hostname": host}
            ) as response:
                body = b""
                for chunk in response.iter_bytes():
                    body += chunk
                    if len(body) > MAX_BYTES:
                        raise FetchRefused("too_large")
                return (
                    response.status_code,
                    response.headers.get("location", ""),
                    response.headers.get("content-type", ""),
                    body,
                )
        except httpx2.TimeoutException as error:
            raise FetchRefused("timeout") from error
        except httpx2.HTTPError as error:
            raise FetchRefused("unreachable") from error

    def get(self, url: str) -> Page:
        """The page at ``url`` as text, or ``FetchRefused`` with the reason."""
        for _ in range(MAX_REDIRECTS + 1):
            status, location, content_type, body = self._ask(url)
            if status in (301, 302, 303, 307, 308):
                if not location:
                    raise FetchRefused("bad_redirect")
                # Checked like the first address: scheme, site and where it really leads.
                url = urljoin(url, location)
                continue
            if status in (401, 403, 429):
                raise FetchRefused("site_refused")
            if status != 200:
                raise FetchRefused(f"http_{status}")
            kind = content_type.split(";")[0].strip().lower()
            if kind not in _TEXT_TYPES:
                raise FetchRefused("not_a_page")
            charset = httpx2.Response(200, headers={"content-type": content_type}).charset_encoding
            try:
                text = body.decode(charset or "utf-8", errors="replace")
            except LookupError:
                text = body.decode("utf-8", errors="replace")
            return Page(url=url, text=text)
        raise FetchRefused("too_many_redirects")
