"""Transit stops: the shared map the commute is judged against.

Seeded from OpenStreetMap by `manage.py seed_transit` and never edited by hand. Each stop has a
mode, because the modes are not worth the same to a commuter: an office a short walk from a
subway station is easier to reach than one served by a bus.
"""

from __future__ import annotations

from typing import ClassVar

from django.db import models

from apps.tenancy.models import CatalogModel


class TransitMode(models.TextChoices):
    SUBWAY = "subway", "Subway"
    LIGHT_RAIL = "light_rail", "Light rail"
    STREETCAR = "streetcar", "Streetcar"
    BUS = "bus", "Bus"


class TransitStop(CatalogModel):
    # OpenStreetMap's id for the node, which is what makes a new seed replace and not duplicate.
    osm_id = models.BigIntegerField(unique=True)
    name = models.CharField(max_length=200, blank=True, default="")
    mode = models.CharField(max_length=12, choices=TransitMode.choices)
    # The rapid-transit lines that call here, such as "Line 1". Empty for streetcar and bus.
    lines = models.JSONField(default=list, blank=True)
    latitude = models.FloatField()
    longitude = models.FloatField()
    seeded_at = models.DateTimeField()

    class Meta:
        indexes: ClassVar = [models.Index(fields=["mode"])]
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=models.Q(mode__in=TransitMode.values), name="transit_stop_mode_valid"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.mode} stop {self.name or self.osm_id}"
