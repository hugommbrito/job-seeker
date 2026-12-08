"""Every model call, kept per user: what it cost, how it ended, and its validated answer.

The answer is stored before anything acts on it, keyed by (task, entity, prompt version, input
hash), so a retried task finds it and never pays for the same call twice. Content sent to the
model is not stored here; the entity it came from holds it.
"""

from __future__ import annotations

from typing import ClassVar

from django.db import models

from apps.tenancy.models import CatalogModel, TenantModel


class CallOutcome(models.TextChoices):
    OK = "ok", "Answered"
    REFUSED = "refused", "Refused by the model"
    TRUNCATED = "truncated", "Cut off at the token limit"
    INVALID = "invalid", "Answer did not match the schema"
    ERROR = "error", "Gateway or network error"
    # Answered, but a concurrent run of the same task had already stored an answer for this
    # input. Kept so that the call's cost is still counted.
    DUPLICATE = "duplicate", "Answered twice"
    # The three below never reached the model.
    UNAVAILABLE = "unavailable", "No gateway configured"
    OVER_BUDGET = "over_budget", "Daily limit reached"
    DENIED = "denied", "Not available to this account"
    # The owner paused the task: nothing was sent, and the work waits (project rule 8).
    PAUSED = "paused", "Paused by the owner"


class Origin(models.TextChoices):
    """Who started the work a call is for. A task's daily limit is set apart for each, so that
    what runs on a schedule cannot use the calls kept for what a person asks for (ADR 0058)."""

    # The schedule: the feed's readings and verdicts, email, sector tags, embeddings.
    AUTOMATIC = "automatic", "On a schedule"
    # A person's action, even when the worker or a sweep retries it later: an application's
    # analysis, a CV, a letter, a posting they add, an office lookup, a CV import, a trial.
    ASKED = "asked", "When you ask"


# Outcomes that reached the model and were billed, which is what the daily limit counts.
BILLED = (
    CallOutcome.OK,
    CallOutcome.REFUSED,
    CallOutcome.TRUNCATED,
    CallOutcome.INVALID,
    CallOutcome.DUPLICATE,
)


class LlmCall(TenantModel):
    task = models.CharField(max_length=32)
    entity_type = models.CharField(max_length=32)
    entity_id = models.BigIntegerField()
    prompt_version = models.CharField(max_length=32)
    input_hash = models.CharField(max_length=64)
    # The model the gateway reports, which may be an alias.
    model = models.CharField(max_length=100, blank=True, default="")
    # The gateway alias the call asked for. Empty on calls made before it was recorded, which
    # all asked for their task's default alias.
    alias = models.CharField(max_length=64, blank=True, default="", db_default="")
    # The effort the call asked for. Empty on calls made before it was recorded, which count as
    # their task's default effort, as an empty alias counts as its default alias.
    effort = models.CharField(max_length=8, blank=True, default="", db_default="")
    # Calls made before it was recorded were given one from the kind of entity they were for.
    origin = models.CharField(
        max_length=16, choices=Origin.choices, default=Origin.AUTOMATIC, db_default="automatic"
    )
    outcome = models.CharField(max_length=16, choices=CallOutcome.choices)
    response = models.JSONField(null=True, blank=True)
    # A machine-readable reason for a failure (an HTTP status, a refusal category), never text
    # from the request or the answer.
    error = models.CharField(max_length=100, blank=True, default="")
    input_tokens = models.PositiveIntegerField(default=0)
    output_tokens = models.PositiveIntegerField(default=0)
    cache_creation_input_tokens = models.PositiveIntegerField(default=0)
    cache_read_input_tokens = models.PositiveIntegerField(default=0)
    estimated_cost_usd = models.DecimalField(max_digits=10, decimal_places=6, null=True, blank=True)
    latency_ms = models.PositiveIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=models.Q(outcome__in=CallOutcome.values), name="llm_call_outcome_valid"
            ),
            models.CheckConstraint(
                condition=models.Q(origin__in=Origin.values), name="llm_call_origin_valid"
            ),
            # One stored answer per input, model and effort: what makes a retried task free,
            # while a trial of the same model at another effort is asked again.
            models.UniqueConstraint(
                fields=[
                    "user",
                    "task",
                    "entity_type",
                    "entity_id",
                    "prompt_version",
                    "input_hash",
                    "alias",
                    "effort",
                ],
                condition=models.Q(outcome="ok"),
                name="llm_call_one_answer_per_input_alias_and_effort",
            ),
        ]
        indexes: ClassVar = [models.Index(fields=["user", "created_at"])]

    def __str__(self) -> str:
        return f"{self.task} call {self.pk} ({self.outcome})"


# --- What the owner sets, what it was before, and what the gateway and the evaluation report.
# Shared rows: one gateway, one set of model settings for the household. No user column: only
# the owner may change them, and the change log says what changed, not who among one owner.


class AiSetting(CatalogModel):
    """A setting the owner changed in the app, over its default from the environment.

    `task:<name>` holds a model task's alias, effort and pause; `limits` the daily limits. The
    value is validated by its Pydantic shape when read (apps.llm.config): a row that does not
    fit is ignored, with a log line, and the default holds.
    """

    key = models.CharField(max_length=64, unique=True)
    value = models.JSONField(default=dict)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self) -> str:
        return f"ai setting {self.key}"


class AiSettingChange(CatalogModel):
    """One change of one setting: the audit trail, and the marks on a task's history."""

    key = models.CharField(max_length=64)
    field = models.CharField(max_length=32)
    before = models.JSONField(null=True, blank=True)
    after = models.JSONField(null=True, blank=True)
    changed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes: ClassVar = [models.Index(fields=["key", "-changed_at"])]

    def __str__(self) -> str:
        return f"{self.key}.{self.field} changed"


class GatewayBudget(CatalogModel):
    """What the gateway says of the worker's key: its spend against its budget, and the aliases
    it may call. Read by the worker, which alone holds the key; one row, replaced each time."""

    spend_usd = models.DecimalField(max_digits=12, decimal_places=6, null=True, blank=True)
    max_budget_usd = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    resets_at = models.DateTimeField(null=True, blank=True)
    # The aliases the key may call; empty when the key may call every alias.
    aliases = models.JSONField(default=list, blank=True)
    checked_at = models.DateTimeField()
    # Why the last check could not read the budget, machine-readable; empty when it did.
    error = models.CharField(max_length=32, blank=True, default="")

    def __str__(self) -> str:
        return "gateway budget"


class EvalOutcome(models.TextChoices):
    MAY_REPLACE = "may_replace", "May replace the current model"
    KEEP = "keep", "Keep the current model"


class EvalResult(CatalogModel):
    """The decision of an `eval_ranking` run for one task on one candidate alias. Numbers and
    names only: nothing of a posting or of anyone's evidence."""

    task = models.CharField(max_length=32)
    alias = models.CharField(max_length=64)
    decision = models.CharField(max_length=16, choices=EvalOutcome.choices)
    # The measures whose drop could not be excluded, when the decision is to keep.
    undecided = models.JSONField(default=list, blank=True)
    max_drop = models.FloatField()
    cases = models.PositiveIntegerField()
    set_name = models.CharField(max_length=100, blank=True, default="")
    ran_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes: ClassVar = [models.Index(fields=["task", "alias", "-ran_at"])]

    def __str__(self) -> str:
        return f"eval of {self.alias} for {self.task}: {self.decision}"
