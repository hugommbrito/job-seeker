from __future__ import annotations

from django.contrib import admin
from django.http import HttpRequest

from apps.sources.models import SourceRun, SourceState
from config.admin import OwnerPermissions, ReadOnly, site


@admin.register(SourceState, site=site)
class SourceStateAdmin(OwnerPermissions, admin.ModelAdmin):  # type: ignore[type-arg]
    list_display = ("source", "paused_until", "pause_reason", "consecutive_failures", "updated_at")
    readonly_fields = (
        "source", "next_request_at", "consecutive_failures", "paused_at", "paused_until",
        "pause_reason", "alerted_at", "updated_at",
    )  # fmt: skip
    actions = ("end_pause",)

    def has_add_permission(self, request: HttpRequest, obj: object = None) -> bool:
        return False

    def has_delete_permission(self, request: HttpRequest, obj: object = None) -> bool:
        return False

    @admin.action(description="End the pause now (only when you know the cause is gone)")
    def end_pause(self, request: HttpRequest, queryset: object) -> None:
        assert hasattr(queryset, "update")
        ended = queryset.update(
            paused_at=None, paused_until=None, pause_reason="", alerted_at=None,
            consecutive_failures=0,
        )  # fmt: skip
        self.message_user(request, f"{ended} source(s) will be asked again at the next run.")


@admin.register(SourceRun, site=site)
class SourceRunAdmin(ReadOnly, admin.ModelAdmin):  # type: ignore[type-arg]
    list_display = ("started_at", "source", "board", "kind", "outcome", "error")
    list_filter = ("source", "kind", "outcome")
    date_hierarchy = "started_at"
