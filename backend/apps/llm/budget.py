"""How much of the gateway's budget the worker's key has spent, asked of the gateway itself.

The key has a hard budget (runbook 7.3); when it is spent every model call fails and the work
waits, with nothing in the app to say why. The worker, which alone holds the key, asks LiteLLM
for the key's own record (`GET /key/info`, answered for the key that asks) and keeps what the
pages need: spend, budget, when it resets and which aliases the key may call. The answer also
repeats the key: it is read for those fields and dropped, never stored or logged.

Owners are told once per budget period when four fifths of it are spent, and once a day while
refused calls name a cause that stops every call (no credit left, the budget spent).
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx2
from django.conf import settings
from django.utils import timezone

from apps.accounts.models import Role, User
from apps.llm.gateway import gateway_key
from apps.llm.models import GatewayBudget
from apps.notifications.service import notify
from apps.tenancy.context import tenant_context

logger = logging.getLogger(__name__)

WARN_AT = Decimal("0.8")
TIMEOUT_SECONDS = 10.0


def _gateway_root(url: str) -> str:
    """The gateway's own address: the app may be set to its Anthropic pass-through route."""
    root = url.rstrip("/")
    return root.removesuffix("/anthropic")


def _decimal(value: object) -> Decimal | None:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        return Decimal(str(value))
    except InvalidOperation:
        return None


def _instant(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def read(transport: httpx2.BaseTransport | None = None) -> dict[str, Any]:
    """The key's spend, budget, reset and aliases; or an error, machine-readable."""
    key = gateway_key()
    if not settings.LLM_GATEWAY_URL or not key:
        return {"error": "no_gateway"}
    try:
        with httpx2.Client(transport=transport, timeout=TIMEOUT_SECONDS) as client:
            response = client.get(
                f"{_gateway_root(settings.LLM_GATEWAY_URL)}/key/info",
                headers={"Authorization": f"Bearer {key}"},
            )
    except httpx2.HTTPError:
        return {"error": "unreachable"}
    if response.status_code != 200:
        return {"error": f"http_{response.status_code}"}
    try:
        info = response.json().get("info")
    except ValueError, AttributeError:
        return {"error": "not_json"}
    if not isinstance(info, dict):
        return {"error": "no_info"}
    aliases = info.get("models")
    return {
        "spend_usd": _decimal(info.get("spend")),
        "max_budget_usd": _decimal(info.get("max_budget")),
        "resets_at": _instant(info.get("budget_reset_at")),
        "aliases": [alias for alias in aliases if isinstance(alias, str)]
        if isinstance(aliases, list)
        else [],
        "error": "",
    }


def check(transport: httpx2.BaseTransport | None = None) -> dict[str, int]:
    """Read the budget, keep it, and warn the owners when most of it is spent."""
    found = read(transport)
    now = timezone.now()
    row = GatewayBudget.objects.first() or GatewayBudget(checked_at=now)
    row.checked_at = now
    row.error = found["error"]
    if not found["error"]:
        row.spend_usd = found["spend_usd"]
        row.max_budget_usd = found["max_budget_usd"]
        row.resets_at = found["resets_at"]
        row.aliases = found["aliases"]
    row.save()
    logger.info("gateway budget checked: %s", row.error or "ok")
    return {"read": int(not found["error"]), "warned": warn(row)}


# Causes a refused call names (`gateway.status_error`) that fail every call until a person acts,
# with what each owner is told. Nothing in the app can fix them, and without a word the work
# just stops: the feed stops being judged, and a CV or letter comes back in the person's words.
BLOCKING: dict[str, tuple[str, str]] = {
    "credit_balance_too_low": (
        "The Anthropic account has no credit left",
        "Every model call fails until credit is bought in the Anthropic Console. Postings "
        "waiting to be judged stay in line; a CV or letter asked for meanwhile has to be asked "
        "for again.",
    ),
    "budget_exceeded": (
        "The model gateway's budget is spent",
        "Every model call fails until the worker key's budget resets or is raised (runbook "
        "7.3). Postings waiting to be judged stay in line; a CV or letter asked for meanwhile "
        "has to be asked for again.",
    ),
}


def tell_if_blocked(error: str) -> int:
    """Outside any tenant context. When a call's error is one no retry fixes, tell each owner,
    once a day while it lasts, that every model call fails until they act."""
    parts = error.split("_", 2)
    cause = parts[2] if len(parts) == 3 and parts[0] == "http" else ""
    if cause not in BLOCKING:
        return 0
    title, body = BLOCKING[cause]
    day = timezone.localdate().isoformat()
    told = 0
    for owner_id in User.objects.filter(role=Role.OWNER).values_list("pk", flat=True):
        with tenant_context(owner_id):
            made = notify(
                kind="gateway_blocked",
                dedupe_key=f"gateway_blocked:{cause}:{day}",
                title=title,
                body=body,
                link="/operations/ai",
            )
        told += made is not None
    return told


def warn(row: GatewayBudget) -> int:
    """Tell each owner, once per budget period, that four fifths of it are spent."""
    if row.error or not row.max_budget_usd or row.spend_usd is None:
        return 0
    if row.spend_usd < row.max_budget_usd * WARN_AT:
        return 0
    period = row.resets_at.date().isoformat() if row.resets_at else "no-reset"
    told = 0
    for owner_id in User.objects.filter(role=Role.OWNER).values_list("pk", flat=True):
        with tenant_context(owner_id):
            made = notify(
                kind="gateway_budget",
                dedupe_key=f"gateway_budget:{period}",
                title="The model gateway's budget is nearly spent",
                body=(
                    f"US$ {row.spend_usd:.2f} of US$ {row.max_budget_usd:.2f}. When it is spent, "
                    "model calls fail and the work waits until it resets or is raised."
                ),
                link="/operations/ai",
            )
        told += made is not None
    return told
