"""What the app knows about the places it collects postings from.

`SourceState` is each source's breaker. It lives in the database because the worker runs
several processes and restarts at every deploy: a pause kept in memory would be forgotten by the
very next process, which would go straight back to a source that had just asked it to stop.
Celery only decides when work is tried; whether a request may be made is decided here.

`SourceRun` is one reading of one board, or one probe. Nothing a source returned is dropped in
silence: what could not be understood is listed on the run (project rule 2).
"""

from __future__ import annotations

from typing import ClassVar

from django.db import models

from apps.companies.models import Company
from apps.tenancy.models import CatalogModel


class Source(models.TextChoices):
    GREENHOUSE = "greenhouse", "Greenhouse"
    LEVER = "lever", "Lever"
    ASHBY = "ashby", "Ashby"
    ADZUNA = "adzuna", "Adzuna"
    # Not sources of postings: OpenStreetMap's two services, asked for transit stops and for
    # where an office's address is. Listed here because they are paced and paused like the rest.
    OVERPASS = "overpass", "OpenStreetMap Overpass"
    NOMINATIM = "nominatim", "OpenStreetMap Nominatim"


class SourceState(CatalogModel):
    source = models.CharField(max_length=16, choices=Source.choices, unique=True)
    # The earliest moment the next request may be made. Each request claims its slot here under
    # a row lock, which is what spaces requests across processes.
    next_request_at = models.DateTimeField(null=True, blank=True)
    consecutive_failures = models.PositiveSmallIntegerField(default=0)
    paused_at = models.DateTimeField(null=True, blank=True)
    paused_until = models.DateTimeField(null=True, blank=True)
    # Machine-readable: "http_429", "http_403" or "failures".
    pause_reason = models.CharField(max_length=32, blank=True, default="")
    # Set when the owner has been told about the current pause, so they are told once.
    alerted_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self) -> str:
        return f"{self.source} state"


class RunKind(models.TextChoices):
    POLL = "poll", "Poll"
    PROBE = "probe", "Probe"


class RunOutcome(models.TextChoices):
    RUNNING = "running", "Running"
    OK = "ok", "OK"
    # The source answered, but not in the documented shape.
    CHANGED = "changed", "Format changed"
    # Not asked: the source was paused, or paused itself during the run.
    PAUSED = "paused", "Paused"
    ERROR = "error", "Error"


class SourceRun(CatalogModel):
    source = models.CharField(max_length=16, choices=Source.choices)
    # The board's name at the source. Empty for an aggregator: what a person searched for is
    # theirs, and is never written to this shared table.
    board = models.CharField(max_length=200, blank=True, default="")
    company = models.ForeignKey(
        Company, null=True, blank=True, on_delete=models.SET_NULL, related_name="source_runs"
    )
    kind = models.CharField(max_length=8, choices=RunKind.choices, default=RunKind.POLL)
    started_at = models.DateTimeField()
    finished_at = models.DateTimeField(null=True, blank=True)
    outcome = models.CharField(
        max_length=16, choices=RunOutcome.choices, default=RunOutcome.RUNNING
    )
    counts = models.JSONField(default=dict, blank=True)
    # Entries the source returned that could not be turned into a posting: its id, its address
    # and a reason. A sample when there are many; the count is always whole.
    unparsable = models.JSONField(default=list, blank=True)
    # A machine-readable reason (an HTTP status, an exception's class), never a message: a
    # message can quote an address with a key in it.
    error = models.CharField(max_length=100, blank=True, default="")

    class Meta:
        indexes: ClassVar = [models.Index(fields=["source", "-started_at"])]
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=models.Q(outcome__in=RunOutcome.values), name="source_run_outcome_valid"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.kind} of {self.source} {self.board} ({self.outcome})"


class ProbeOutcome(models.TextChoices):
    FOUND = "found", "A board with one of its jobs on it"
    # A board answered under a guessed name, but none of its jobs was one the search had found:
    # most likely another company of a similar name.
    UNCONFIRMED = "unconfirmed", "A board, but not with its jobs"
    NONE = "none", "No board on any system the app reads"


class EmployerProbe(CatalogModel):
    """What was found when an employer an aggregator named was looked for on the job boards.

    Shared: an employer's name and whether it has a public board are public facts, and which
    person's search named it is not written here. Kept so that each employer is looked for once
    a month at most, and so that a later result under the same name reaches the same company.
    """

    # The name reduced to what makes two spellings the same company (apps.sources.linking).
    name_key = models.CharField(max_length=200, unique=True)
    name = models.CharField(max_length=200)
    outcome = models.CharField(max_length=16, choices=ProbeOutcome.choices)
    company = models.ForeignKey(
        Company, null=True, blank=True, on_delete=models.SET_NULL, related_name="probes"
    )
    probed_at = models.DateTimeField()

    def __str__(self) -> str:
        return f"probe of {self.name_key}: {self.outcome}"
