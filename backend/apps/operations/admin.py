from __future__ import annotations

from django.contrib import admin

from apps.operations.models import TaskRun
from config.admin import ReadOnly, site


@admin.register(TaskRun, site=site)
class TaskRunAdmin(ReadOnly, admin.ModelAdmin):  # type: ignore[type-arg]
    list_display = ("started_at", "name", "outcome", "error")
    list_filter = ("name", "outcome")
    date_hierarchy = "started_at"
