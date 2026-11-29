from __future__ import annotations

from django.contrib import admin

from apps.geo.models import TransitStop
from config.admin import ReadOnly, site


@admin.register(TransitStop, site=site)
class TransitStopAdmin(ReadOnly, admin.ModelAdmin):  # type: ignore[type-arg]
    """The seeded stops, to look at. `manage.py seed_transit` is what writes them."""

    list_display = ("name", "mode", "lines", "latitude", "longitude", "seeded_at")
    list_filter = ("mode",)
    search_fields = ("name",)
