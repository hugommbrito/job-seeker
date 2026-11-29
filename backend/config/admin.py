"""The admin site: the owner's tool for the shared catalog, and nothing else.

Three things differ from Django's own admin, each for a reason:

* **Who.** The user model has roles, not Django's staff flag and permission tables. Here the
  owner may do everything the site offers and nobody else may open it. Every model registered
  on it takes its permissions from that one rule.
* **What.** Only shared and operational tables are registered: companies, offices, collected
  postings, the sources' state and runs. No per-user table ever is: the admin does not go
  through row-level security as a person does, and a test fails if one is registered.
* **Where.** It is not part of the public site. `config.admin_host` serves this URLconf only
  to requests addressed to an internal host, which the public proxy never forwards.

Sign-in here goes through the same failed-attempt throttle as the app's own.
"""

from __future__ import annotations

import functools
import inspect
from collections.abc import Callable
from typing import Any

from django.contrib import admin
from django.contrib.admin.forms import AdminAuthenticationForm
from django.core.exceptions import ValidationError
from django.http import HttpRequest
from django.urls import URLPattern, URLResolver

from apps.accounts import throttle
from apps.accounts.demo import demo_denied
from apps.accounts.models import Role


def is_owner(request: HttpRequest) -> bool:
    user = request.user
    return bool(user.is_authenticated and getattr(user, "role", None) == Role.OWNER)


class OwnerAuthenticationForm(AdminAuthenticationForm):
    """Email and password, counted against the app's sign-in throttle, for the owner only."""

    def clean(self) -> dict[str, Any]:
        email = self.cleaned_data.get("username") or ""
        address = throttle.client_address(self.request) if self.request else ""
        if throttle.seconds_until_allowed(email, address):
            raise ValidationError("Too many failed sign-in attempts. Try again later.")
        try:
            cleaned = super().clean()
        except ValidationError:
            throttle.record_failure(email, address)
            raise
        throttle.record_success(email, address)
        return cleaned

    def confirm_login_allowed(self, user: Any) -> None:
        # The same message as a wrong password: this page does not say who has an account.
        if getattr(user, "role", None) != Role.OWNER:
            raise ValidationError(
                self.error_messages["invalid_login"],
                code="invalid_login",
                params={"username": self.username_field.verbose_name},
            )


def _marked(view: Callable[..., Any]) -> Callable[..., Any]:
    """The view, marked as denied to the guest.

    Some of the admin's views are bound methods, which cannot carry a mark of their own; those
    are wrapped in a plain function that can.
    """
    if not inspect.ismethod(view):
        return demo_denied(view)

    @functools.wraps(view)
    def wrapped(*args: Any, **kwargs: Any) -> Any:
        return view(*args, **kwargs)

    return demo_denied(wrapped)


def _mark(patterns: list[Any]) -> None:
    for entry in patterns:
        if isinstance(entry, URLResolver):
            _mark(entry.url_patterns)
        elif isinstance(entry, URLPattern):
            entry.callback = _marked(entry.callback)


class OwnerAdminSite(admin.AdminSite):
    site_header = "job-seeker: catalog and operations"
    site_title = "job-seeker admin"
    index_title = "Shared data"
    login_form = OwnerAuthenticationForm

    def has_permission(self, request: HttpRequest) -> bool:
        return is_owner(request)

    def get_urls(self) -> list[Any]:
        urls = super().get_urls()
        # Every admin view states that the guest may not call it, like every other route.
        _mark(urls)
        return urls


site = OwnerAdminSite(name="owner_admin")


class OwnerPermissions:
    """For every model and inline on the site: the owner may, nobody else may."""

    def has_module_permission(self, request: HttpRequest) -> bool:
        return is_owner(request)

    def has_view_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return is_owner(request)

    def has_add_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return is_owner(request)

    def has_change_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return is_owner(request)

    def has_delete_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return is_owner(request)


class ReadOnly(OwnerPermissions):
    """For records the app writes and a person only reads."""

    def has_add_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return False

    def has_change_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return False

    def has_delete_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return False
