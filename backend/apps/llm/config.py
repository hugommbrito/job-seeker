"""What each model task is asked of: which gateway alias, at what effort, with what limit.

The defaults are LLM_TASKS, from the environment. Read here at the moment of each call, so
that the one place that knows a task's model is this.
"""

from __future__ import annotations

from dataclasses import dataclass

from django.conf import settings


@dataclass(frozen=True)
class Spec:
    alias: str
    effort: str
    max_tokens: int
    timeout: float | None = None
    paused: bool = False

    @property
    def model(self) -> str:
        """The model behind the alias, as the gateway's configuration names it."""
        return settings.LLM_GATEWAY_ALIASES.get(self.alias, self.alias)


def spec_for(task: str) -> Spec:
    """How a task is asked of the model now."""
    if task == "embedder":
        return Spec(alias=settings.EMBEDDING_ALIAS, effort="", max_tokens=0)
    defaults = settings.LLM_TASKS[task]
    return Spec(
        alias=defaults["model"],
        effort=defaults["effort"],
        max_tokens=defaults["max_tokens"],
        timeout=defaults.get("timeout"),
    )
