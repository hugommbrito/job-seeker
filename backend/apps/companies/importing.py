"""Loading companies and their offices into the shared catalog from a file.

The file is how a researched watchlist reaches the catalog: it is written and reviewed outside
the repository (which companies someone targets is nobody else's business), then loaded on the
server by the owner. Loading it twice changes nothing: a company is recognised by its board,
or by its name when it has none, and an office by its address.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Annotated, Any, Self

import pydantic
from django.db import transaction
from pydantic import Field, StringConstraints

from apps.companies.models import AtsType, Company, CompanyOffice
from apps.sources.detect import SLUG

Text = Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)]
Short = Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)]
Tag = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]


class Strict(pydantic.BaseModel):
    model_config = pydantic.ConfigDict(extra="forbid")


class OfficeEntry(Strict):
    label: Short = ""
    address: Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=300)]
    city: Short = ""
    region: Short = ""
    country: Short = ""
    latitude: Annotated[Decimal, Field(ge=-90, le=90, max_digits=9, decimal_places=6)] | None = None
    longitude: Annotated[Decimal, Field(ge=-180, le=180, max_digits=9, decimal_places=6)] | None = (
        None
    )
    # Who placed the coordinates: "manual", or a geocoder's name.
    geocode_source: Annotated[str, StringConstraints(max_length=32)] = ""
    verified_on: date | None = None

    @pydantic.model_validator(mode="after")
    def _coordinates_are_a_pair(self) -> Self:
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("give both coordinates or neither")
        return self


class CompanyEntry(Strict):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    site: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = ""
    ats_type: AtsType = AtsType.NONE
    ats_slug: Short = ""
    tags: Annotated[list[Tag], Field(max_length=20)] = Field(default_factory=list)
    email_domains: Annotated[list[Short], Field(max_length=20)] = Field(default_factory=list)
    offices: Annotated[list[OfficeEntry], Field(max_length=20)] = Field(default_factory=list)

    @pydantic.model_validator(mode="after")
    def _board_is_whole(self) -> Self:
        if (self.ats_type == AtsType.NONE) != (self.ats_slug == ""):
            raise ValueError("a board needs both its system and its name")
        if self.ats_slug and not SLUG.match(self.ats_slug):
            raise ValueError("the board's name has characters a board's name cannot have")
        if self.site and not self.site.lower().startswith(("https://", "http://")):
            raise ValueError("the site must be an http or https address")
        return self


class CatalogFile(Strict):
    companies: Annotated[list[CompanyEntry], Field(max_length=500)]


def parse(data: Any) -> CatalogFile:
    """Validate the whole file before anything is written. Raises ``pydantic.ValidationError``."""
    return CatalogFile.model_validate(data)


def _existing(entry: CompanyEntry) -> Company | None:
    if entry.ats_type != AtsType.NONE:
        return Company.objects.filter(
            ats_type=entry.ats_type, ats_slug__iexact=entry.ats_slug
        ).first()
    return Company.objects.filter(ats_type=AtsType.NONE, name__iexact=entry.name).first()


def _same_address(first: str, second: str) -> bool:
    return " ".join(first.lower().split()) == " ".join(second.lower().split())


def load(catalog: CatalogFile, *, dry_run: bool = False) -> dict[str, int]:
    """Create what is new and update what changed. All of it, or nothing."""
    counts = {"created": 0, "updated": 0, "unchanged": 0, "offices_added": 0, "offices_updated": 0}
    with transaction.atomic():
        for entry in catalog.companies:
            company = _existing(entry)
            fields = {
                "name": entry.name,
                "site": entry.site,
                "ats_type": entry.ats_type,
                "ats_slug": entry.ats_slug,
                "tags": entry.tags,
                "email_domains": entry.email_domains,
            }
            if company is None:
                company = Company.objects.create(**fields)
                counts["created"] += 1
            elif any(getattr(company, name) != value for name, value in fields.items()):
                for name, value in fields.items():
                    setattr(company, name, value)
                company.save()
                counts["updated"] += 1
            else:
                counts["unchanged"] += 1

            offices = list(company.offices.all())
            for wanted in entry.offices:
                values = wanted.model_dump()
                office = next(
                    (o for o in offices if _same_address(o.address, wanted.address)), None
                )
                if office is None:
                    CompanyOffice.objects.create(company=company, **values)
                    counts["offices_added"] += 1
                elif any(getattr(office, name) != value for name, value in values.items()):
                    for name, value in values.items():
                        setattr(office, name, value)
                    office.save()
                    counts["offices_updated"] += 1
        if dry_run:
            transaction.set_rollback(True)
    return counts
