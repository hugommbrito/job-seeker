from __future__ import annotations

from typing import Any

from django.contrib import admin
from django.db.models import Count, F, Q, QuerySet
from django.http import HttpRequest

from apps.companies.models import Company, CompanyOffice, OfficeLookup, OfficeSearch
from config.admin import OwnerPermissions, ReadOnly, site


class OfficeInline(OwnerPermissions, admin.TabularInline):  # type: ignore[type-arg]
    model = CompanyOffice
    extra = 0
    fields = (
        "label", "address", "city", "region", "country", "latitude", "longitude",
        "geocode_source", "verified_on",
    )  # fmt: skip


class OfficeSearchInline(ReadOnly, admin.TabularInline):  # type: ignore[type-arg]
    """What the map found under the company's name, city by city (ADR 0055). Written by the
    worker; deleting one has the company searched for again in that city."""

    model = OfficeSearch
    extra = 0
    verbose_name = "search on the map by name"
    verbose_name_plural = "searches on the map by name"
    fields = ("city", "name", "address", "latitude", "longitude", "reference", "searched_at")
    readonly_fields = fields

    def has_delete_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        # Nobody's rows point at a search: it can go, to be asked again.
        return OwnerPermissions.has_delete_permission(self, request, obj)


class OfficeLookupInline(ReadOnly, admin.TabularInline):  # type: ignore[type-arg]
    """What a model with web search found on the company's site, city by city (ADR 0057).
    Deleting one lets a person ask for it again; the call itself stays on its record, without
    the source it was built from."""

    model = OfficeLookup
    extra = 0
    verbose_name = "lookup on the company's site"
    verbose_name_plural = "lookups on the company's site"
    fields = (
        "city", "domain", "status", "outcome", "address", "page", "quote", "latitude",
        "longitude", "requested_at", "finished_at",
    )  # fmt: skip
    readonly_fields = fields

    def has_delete_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return OwnerPermissions.has_delete_permission(self, request, obj)


@admin.register(Company, site=site)
class CompanyAdmin(OwnerPermissions, admin.ModelAdmin):  # type: ignore[type-arg]
    list_display = ("name", "ats_type", "ats_slug", "active", "open_postings", "next_poll_at")
    list_filter = ("ats_type", "active")
    search_fields = ("name", "ats_slug")
    readonly_fields = ("next_poll_at", "created_at", "updated_at")
    inlines = (OfficeInline, OfficeSearchInline, OfficeLookupInline)
    actions = ("read_now",)

    def has_delete_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        # A company is switched off (`active`), never deleted. People's own rows point at it
        # and at its postings (who follows it, what was scored), and this process can see only
        # the signed-in owner's: a delete would be refused by the database half-way through.
        return False

    def get_queryset(self, request: HttpRequest) -> QuerySet[Company]:
        companies: QuerySet[Company] = super().get_queryset(request)
        # The board's own postings, as on the Companies page: a search result with this
        # employer's name is attached to the company too, and is often the same job again.
        return companies.annotate(
            open_count=Count(
                "postings",
                filter=Q(postings__closed_at__isnull=True, postings__source=F("ats_type")),
            )
        )

    @admin.display(description="Open on its board", ordering="open_count")
    def open_postings(self, company: Any) -> int:
        return int(company.open_count)

    @admin.action(description="Read these boards at the next run")
    def read_now(self, request: HttpRequest, queryset: QuerySet[Company]) -> None:
        updated = queryset.update(next_poll_at=None)
        self.message_user(request, f"{updated} board(s) are due now.")
