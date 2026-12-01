"""Whose mail is worked on."""

from __future__ import annotations

from apps.accounts.models import Role, User


def people() -> list[int]:
    # The guest has no mailbox, and nothing of theirs may reach a mail server or a model.
    return list(User.objects.exclude(role=Role.DEMO).values_list("pk", flat=True))
