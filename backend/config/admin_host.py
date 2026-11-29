"""Serves the admin to requests addressed to an internal host, and to no others.

The public URLconf has no admin route at all. When a request's host is one of
`DJANGO_ADMIN_HOSTS`, this swaps in the admin's URLconf for that request. The public proxy
forwards only the public hostname, so a host listed here is reachable only from inside: in
practice through an SSH tunnel to the container. With the setting empty, which is the default,
the admin is not served anywhere.
"""

from __future__ import annotations

from collections.abc import Callable

from django.conf import settings
from django.http import HttpRequest, HttpResponse


class AdminHostMiddleware:
    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        # get_host() refuses a host that is not allowed at all, before this compares anything.
        if settings.ADMIN_HOSTS and request.get_host().lower() in settings.ADMIN_HOSTS:
            request.urlconf = "config.urls_admin"
        return self.get_response(request)
