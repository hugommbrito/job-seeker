"""What each model task is asked of, and the daily limits, as they stand now.

The defaults come from the environment (LLM_TASKS, LLM_DAILY_CALLS_PER_USER).
The owner can change them in the app; each change is a row (`AiSetting`), validated by its
Pydantic shape when read, so a row that does not fit is ignored with a log line and the default
holds. Read at the moment of each call: a change takes effect at the next call, with no deploy.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Annotated, Any

import pydantic
from django.conf import settings
from django.db import transaction

from apps.llm.models import AiSetting, AiSettingChange, Origin

logger = logging.getLogger(__name__)

EMBEDDER = "embedder"

# A task's own daily limit, for one origin: none means only the account's limit holds it.
PerDay = Annotated[int, pydantic.Field(ge=0, le=10_000)] | None


class TaskSetting(pydantic.BaseModel):
    """The owner's choices for one task; a missing value is the default's."""

    model_config = pydantic.ConfigDict(extra="forbid")

    alias: str | None = None
    effort: str | None = None
    paused: bool = False
    # Calls that reach the model in any 24 hours for this task, apart for the schedule's work
    # and for what a person asks for (ADR 0058).
    automatic_per_day: PerDay = None
    asked_per_day: PerDay = None

    @pydantic.field_validator("alias")
    @classmethod
    def _known_alias(cls, alias: str | None) -> str | None:
        if alias is not None and (alias not in settings.LLM_GATEWAY_ALIASES or alias == EMBEDDER):
            raise ValueError(f"not an alias a task can use: {alias}")
        return alias

    @pydantic.field_validator("effort")
    @classmethod
    def _known_effort(cls, effort: str | None) -> str | None:
        if effort is not None and effort not in settings.LLM_EFFORTS:
            raise ValueError(f"not an effort: {effort}")
        return effort


class LimitSetting(pydantic.BaseModel):
    model_config = pydantic.ConfigDict(extra="forbid")

    daily_calls: Annotated[int, pydantic.Field(ge=1, le=10_000)] | None = None


@dataclass(frozen=True)
class Spec:
    alias: str
    effort: str
    max_tokens: int
    timeout: float | None = None
    paused: bool = False
    default_alias: str = ""
    default_effort: str = ""

    @property
    def model(self) -> str:
        """The model behind the alias, as the gateway's configuration names it."""
        return settings.LLM_GATEWAY_ALIASES.get(self.alias, self.alias)

    @property
    def aliases_of_record(self) -> set[str]:
        """The values `llm_calls.alias` takes for a call made with this alias. A call recorded
        before aliases were recorded has none, and asked for its task's default."""
        return {self.alias, ""} if self.alias == self.default_alias else {self.alias}

    @property
    def efforts_of_record(self) -> set[str]:
        """The values `llm_calls.effort` takes for a call made at this effort. A call recorded
        before efforts were recorded has none, and counts as its task's default effort."""
        return {self.effort, ""} if self.effort == self.default_effort else {self.effort}


def _stored[ShapeT: pydantic.BaseModel](key: str, shape: type[ShapeT]) -> ShapeT:
    row = AiSetting.objects.filter(key=key).first()
    if row is None:
        return shape()
    try:
        return shape.model_validate(row.value)
    except pydantic.ValidationError:
        logger.warning("ai setting %s does not fit its shape; the default holds", key)
        return shape()


def task_setting(task: str) -> TaskSetting:
    return _stored(f"task:{task}", TaskSetting)


def spec_for(task: str) -> Spec:
    """How a task is asked of the model now."""
    if task == EMBEDDER:
        return Spec(alias=settings.EMBEDDING_ALIAS, effort="", max_tokens=0)
    defaults = settings.LLM_TASKS[task]
    chosen = task_setting(task)
    return Spec(
        alias=chosen.alias or defaults["model"],
        effort=chosen.effort or defaults["effort"],
        max_tokens=defaults["max_tokens"],
        timeout=defaults.get("timeout"),
        paused=chosen.paused,
        default_alias=defaults["model"],
        default_effort=defaults["effort"],
    )


def daily_calls_per_user() -> int:
    """Calls that reach the model per person in any 24 hours, every task together."""
    return _stored("limits", LimitSetting).daily_calls or settings.LLM_DAILY_CALLS_PER_USER


def default_per_day(task: str, origin: Origin) -> int | None:
    """A task's own daily limit for one origin, from the environment; none when it has none."""
    if task == EMBEDDER:
        return None
    value: int | None = settings.LLM_TASKS[task].get(f"{Origin(origin).value}_per_day")
    return value


def per_day(task: str, origin: Origin) -> int | None:
    """A task's own daily limit for one origin now, inside the account's: the owner's, or the
    default. None when the task has no limit of its own for it."""
    if task == EMBEDDER:
        return None
    chosen: int | None = getattr(task_setting(task), f"{Origin(origin).value}_per_day")
    return default_per_day(task, origin) if chosen is None else chosen


def change(key: str, shape: type[pydantic.BaseModel], fields: dict[str, Any]) -> list[str]:
    """Set the given fields of a setting, recording each one that changed. Returns their names.
    Raises ``pydantic.ValidationError`` when the result does not fit the shape."""
    with transaction.atomic():
        row = AiSetting.objects.select_for_update().filter(key=key).first()
        before = dict(row.value) if row is not None else {}
        after = shape.model_validate({**before, **fields}).model_dump(exclude_defaults=True)
        changed = sorted(
            name for name in set(before) | set(after) if before.get(name) != after.get(name)
        )
        if not changed:
            return []
        AiSetting.objects.update_or_create(key=key, defaults={"value": after})
        AiSettingChange.objects.bulk_create(
            AiSettingChange(key=key, field=name, before=before.get(name), after=after.get(name))
            for name in changed
        )
    return changed
