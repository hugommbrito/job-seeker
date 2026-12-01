"""Building the guest's synthetic tenant from demo/persona.json.

The persona is data, loaded through the same validation and importer as a user's own (project
rule 3: no profile is defined in code). Dates are written relative to the day of seeding, as
"-12d" or "+3d", so the demo never looks stale. Only the guest's own rows are touched.
"""

from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from django.contrib.auth.hashers import make_password
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import Role, User
from apps.applications import importer
from apps.applications.models import Application
from apps.cv import details
from apps.cv.api import AnswerIn
from apps.cv.models import Answer
from apps.documents.models import Document
from apps.documents.store import document_store
from apps.documents.uploads import inspect
from apps.experience import bank
from apps.notifications.service import notify
from apps.profiles.models import Profile, Track
from apps.profiles.settings import HardFilters, NotifySettings, TrackFilters
from apps.tenancy import classification
from apps.tenancy.context import tenant_context

_RELATIVE = re.compile(r"^([+-]\d{1,4})d$")


def resolve_dates(value: Any, today: date) -> Any:
    """Turn every "-12d" in the structure into the ISO date twelve days before ``today``."""
    if isinstance(value, dict):
        return {key: resolve_dates(item, today) for key, item in value.items()}
    if isinstance(value, list):
        return [resolve_dates(item, today) for item in value]
    if isinstance(value, str) and (match := _RELATIVE.match(value)):
        return (today + timedelta(days=int(match[1]))).isoformat()
    return value


def load(path: Path, today: date) -> dict[str, Any]:
    data: dict[str, Any] = resolve_dates(json.loads(path.read_text(encoding="utf-8")), today)
    return data


def guest(email: str) -> User:
    """The guest account, created when missing. With no password, only the guest route signs
    it in."""
    user = User.objects.filter(email=email).first()
    if user is None:
        user = User(email=email, role=Role.DEMO, password=make_password(None))
        user.save()
    elif user.role != Role.DEMO:
        raise ValueError("The demo email belongs to an account that is not the guest.")
    return user


def rebuild(user: User, persona: dict[str, Any]) -> dict[str, int]:
    """Replace everything the guest owns with the persona. Runs as the guest."""
    counts: dict[str, int] = {}
    with tenant_context(user.pk), transaction.atomic():
        for model in classification.tenant_models():
            model._default_manager.all().delete()

        profile = persona.get("profile", {})
        home = profile.get("home")
        Profile.objects.create(
            timezone=profile.get("timezone", "America/Toronto"),
            hard=HardFilters.model_validate(profile.get("hard", {})).model_dump(mode="json"),
            notify=NotifySettings.model_validate(profile.get("notify", {})).model_dump(mode="json"),
            home_label=home["label"] if home else "",
            home_latitude=home["latitude"] if home else None,
            home_longitude=home["longitude"] if home else None,
            onboarded_at=timezone.now(),
        )
        for track in persona.get("tracks", []):
            Track.objects.create(
                name=track["name"],
                target_titles=track.get("target_titles", []),
                summary=track.get("summary", ""),
                filter_overrides=TrackFilters.model_validate(
                    track.get("filter_overrides", {})
                ).model_dump(mode="json", exclude_none=True),
            )

        # Through the same shapes as the API, so a mistake in the file fails the seed.
        tracks = dict(Track.objects.values_list("name", "pk"))
        counts["bullets"] = 0
        for entry in persona.get("experience", []):
            role = bank.create_role(
                bank.RoleFields.model_validate(
                    {name: value for name, value in entry.items() if name != "bullets"}
                )
            )
            for bullet in entry.get("bullets", []):
                names = bullet.get("tracks", [])
                fields = {name: value for name, value in bullet.items() if name != "tracks"}
                bank.add_bullet(
                    role,
                    bank.BulletFields.model_validate(
                        {**fields, "track_ids": [tracks[name] for name in names]}
                    ),
                )
                counts["bullets"] += 1

        # What the guest's CVs would say above the experience, and their screening answers.
        details.save(details.Details.model_validate(persona.get("cv_details", {})))
        for answer in persona.get("answers", []):
            Answer.objects.create(**AnswerIn.model_validate(answer).model_dump())
        counts["answers"] = len(persona.get("answers", []))

        rows, errors = importer.validate(persona.get("applications", []))
        if errors:
            raise ValueError("The demo persona is invalid: " + "; ".join(errors))
        counts["applications"] = importer.import_rows(rows).created
        applications = list(Application.objects.order_by("id"))

        for document in persona.get("documents", []):
            content = document["content"].encode()
            accepted = inspect(document["filename"], content)
            stored = Document.objects.create(
                application=applications[document["application"]],
                kind=document.get("kind", "other"),
                filename=accepted.filename,
                content_type=accepted.content_type,
                size=accepted.size,
                sha256=accepted.sha256,
            )
            document_store().save(stored, content)

        for number, item in enumerate(persona.get("notifications", [])):
            application = applications[item["application"]] if "application" in item else None
            notify(
                kind=item.get("kind", "demo"),
                dedupe_key=f"demo:{number}",
                title=item["title"],
                body=item.get("body", ""),
                link=f"/applications/{application.pk}" if application else "",
                application=application,
            )
        counts["notifications"] = len(persona.get("notifications", []))
        counts["mail"] = _mail(persona.get("mail", []), applications)
    return counts


def _mail(items: list[dict[str, Any]], applications: list[Application]) -> int:
    """A made-up inbox: each email already read, with its proposal waiting. In the tenant
    context. No mailbox is connected and nothing reaches a mail server or a model."""
    from apps.mail.linking import Candidate
    from apps.mail.models import (
        FetchOutcome,
        LinkState,
        MailMessage,
        MailProposal,
        MailReading,
        ReadingStatus,
    )
    from apps.mail.parsing import parse_headers
    from apps.mail.proposing import target

    for number, item in enumerate(items, start=1):
        sender = item["sender"]
        address, _ = parse_headers(f"From: {sender}\r\n\r\n".encode())
        message = MailMessage.objects.create(
            folder="demo",
            uidvalidity=0,
            uid=number,
            message_key=f"<demo-{number}@demo.invalid>",
            from_address=address,
            from_name=sender.split("<", 1)[0].strip(),
            subject=item["subject"],
            # Mid-afternoon on the persona's day, in UTC.
            sent_at=datetime.fromisoformat(f"{item['sent']}T14:00:00+00:00"),
            admitted_by=address.rpartition("@")[2],
            admitted_because=item["admitted_because"],
            authentication={
                "by": "mx.demo.invalid",
                "dkim": "pass",
                "spf": "pass",
                "dmarc": "pass",
            },
            text=item["text"],
            size=len(item["text"]),
            outcome=FetchOutcome.STORED,
        )
        reading = MailReading.objects.create(
            message=message,
            status=ReadingStatus.READ,
            prompt_version="demo",
            read_at=timezone.now(),
            **item["reading"],
        )
        application = applications[item["application"]] if "application" in item else None
        stage, outcome = target(reading)
        MailProposal.objects.create(
            message=message,
            link=LinkState.MATCHED if application else LinkState.NONE,
            application=application,
            candidates=[Candidate(application.pk, 1.0, ["company", "role"]).as_json()]
            if application
            else [],
            target_stage=stage,
            target_outcome=outcome,
        )
    return len(items)
