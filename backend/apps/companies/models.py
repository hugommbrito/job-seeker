"""Companies and their offices: the shared catalog a watchlist is made from.

Shared by every user and carrying no user column: which company a person follows is their own
row elsewhere, never a mark on these. A company with an applicant-tracking system and a board
name is one whose postings the app collects through that system's public API.
"""

from __future__ import annotations

from typing import ClassVar

from django.db import models

from apps.tenancy.models import CatalogModel


class AtsType(models.TextChoices):
    GREENHOUSE = "greenhouse", "Greenhouse"
    LEVER = "lever", "Lever"
    ASHBY = "ashby", "Ashby"
    NONE = "none", "None"


# A ceiling on what members and discovery can add to the shared catalog: each company is a
# board to read every few hours.
MAX_COMPANIES = 300


class Company(CatalogModel):
    name = models.CharField(max_length=200)
    site = models.URLField(max_length=500, blank=True, default="")
    ats_type = models.CharField(max_length=16, choices=AtsType.choices, default=AtsType.NONE)
    # The company's name on its board: the last part of the board's address.
    ats_slug = models.CharField(max_length=100, blank=True, default="")
    # Domains its recruiters write from, for the email reader of a later phase.
    email_domains = models.JSONField(default=list, blank=True)
    # What the company is ("fintech", "ai"), matched against a profile's preferred domains.
    tags = models.JSONField(default=list, blank=True)
    # Off stops the polling without losing the company or its postings.
    active = models.BooleanField(default=True)
    # When its board is next due. Empty means now. Kept in the database, not in the scheduler,
    # because the scheduler forgets everything at each deploy.
    next_poll_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name_plural = "companies"
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=models.Q(ats_type__in=AtsType.values), name="company_ats_type_valid"
            ),
            # A board needs a name, and a name needs a board.
            models.CheckConstraint(
                condition=(
                    models.Q(ats_type=AtsType.NONE, ats_slug="")
                    | (~models.Q(ats_type=AtsType.NONE) & ~models.Q(ats_slug=""))
                ),
                name="company_board_is_whole",
            ),
            models.UniqueConstraint(
                fields=["ats_type", "ats_slug"],
                condition=~models.Q(ats_type="none"),
                name="company_one_per_board",
            ),
        ]

    def __str__(self) -> str:
        return self.name


class CompanyOffice(CatalogModel):
    """Where a company's people work. The commute is measured to one of these.

    Coordinates are of a street address, entered by a person or found by a geocoder and
    recorded as such. A city's centre is never stored as an office: it would make every posting
    in that city look equally close.
    """

    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name="offices")
    label = models.CharField(max_length=100, blank=True, default="")
    address = models.CharField(max_length=300)
    city = models.CharField(max_length=100, blank=True, default="")
    region = models.CharField(max_length=100, blank=True, default="")
    country = models.CharField(max_length=100, blank=True, default="")
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    # Who placed the coordinates: "manual", or the name of a geocoder. Empty with none.
    geocode_source = models.CharField(max_length=32, blank=True, default="")
    verified_on = models.DateField(null=True, blank=True)

    class Meta:
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=(
                    models.Q(latitude__isnull=True, longitude__isnull=True)
                    | models.Q(latitude__isnull=False, longitude__isnull=False)
                ),
                name="company_office_coordinates_are_a_pair",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.company} office: {self.label or self.address}"


class OfficeSearch(CatalogModel):
    """What a geocoder answered when asked for a company by its name in a city (ADR 0055).

    Asked once per company and city, and kept whatever the answer, so that the geocoder is not
    asked again. A place found is only a suggestion: another business can share the name, so a
    person confirms it before it becomes the company's office.
    """

    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name="office_searches")
    city = models.CharField(max_length=100)
    # The geocoder that was asked.
    source = models.CharField(max_length=32)
    searched_at = models.DateTimeField(auto_now_add=True)
    # The place found; empty, with no coordinates, when none was.
    name = models.CharField(max_length=300, blank=True, default="")
    address = models.CharField(max_length=300, blank=True, default="")
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    # The place on OpenStreetMap, such as "node/123", for a link a person can check.
    reference = models.CharField(max_length=64, blank=True, default="")

    class Meta:
        constraints: ClassVar = [
            models.UniqueConstraint(fields=["company", "city"], name="office_search_once"),
            models.CheckConstraint(
                condition=(
                    models.Q(latitude__isnull=True, longitude__isnull=True)
                    | models.Q(latitude__isnull=False, longitude__isnull=False)
                ),
                name="office_search_coordinates_are_a_pair",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.company} in {self.city}: {self.name or 'nothing found'}"


class LookupStatus(models.TextChoices):
    LOOKING = "looking", "Looking"
    FOUND = "found", "Found"
    NOTHING_FOUND = "nothing_found", "Nothing that could be checked"
    # The call did not run or did not answer; a person may ask again.
    NOT_EVALUATED = "not_evaluated", "Not evaluated"


class OfficeLookup(CatalogModel):
    """An office looked up on the company's own site by a model with web search (ADR 0057).

    Asked for by a person, once per company and city, and kept for everyone like a search on the
    map. The address is kept only when the words of a page on the site, as the search returned
    them, contain it; it is still only offered, for a person to confirm.
    """

    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name="office_lookups")
    city = models.CharField(max_length=100)
    # The site searched, as a bare domain ("example.com").
    domain = models.CharField(max_length=253)
    status = models.CharField(max_length=16, choices=LookupStatus.choices)
    requested_at = models.DateTimeField()
    finished_at = models.DateTimeField(null=True, blank=True)
    # Why it was not evaluated: the call's outcome, such as "over_budget".
    outcome = models.CharField(max_length=32, blank=True, default="")
    address = models.CharField(max_length=300, blank=True, default="")
    # The page whose words show the address, and those words.
    page = models.URLField(max_length=2000, blank=True, default="")
    quote = models.CharField(max_length=1000, blank=True, default="")
    # Other pages of the site the search found ({"url", "title"}), for a person to read.
    pages = models.JSONField(default=list, blank=True)
    # Where the geocoder placed the address, when one is switched on and could.
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)

    class Meta:
        constraints: ClassVar = [
            models.UniqueConstraint(fields=["company", "city"], name="office_lookup_once"),
            models.CheckConstraint(
                condition=models.Q(status__in=LookupStatus.values), name="office_lookup_status"
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(latitude__isnull=True, longitude__isnull=True)
                    | models.Q(latitude__isnull=False, longitude__isnull=False)
                ),
                name="office_lookup_coordinates_are_a_pair",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.company} in {self.city} on {self.domain}: {self.status}"
