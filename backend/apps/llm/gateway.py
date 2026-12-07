"""The one place that talks to a model: the official Anthropic SDK, pointed at the LiteLLM gateway.

Each call asks for JSON matching a Pydantic model, with adaptive thinking and an explicit effort,
and no sampling parameters. The stop reason is read before the content: a refusal or a cut-off
answer is a failure with a reason, never a half-read result. The answer is validated here, after
that check, with the same model the schema came from.

No call made through this module carries tools, and its output is only ever data: posting and
email text is untrusted (project rule 6), and the worst an injected instruction can do is put a
wrong value in a field that code checks and a person reviews.

The one exception is Anthropic's server-side web search, for looking an office up on a
company's own site (ADR 0057). It runs on Anthropic's side and reaches nothing here. Such a call
asks for no JSON, since the citations a search returns cannot be had with it: its answer is the
model's text with the page excerpts the API cites and the results it found, put into
``SearchAnswer`` here, for code to check word for word.

Only the worker calls this. The gateway key is read when a call is made, not at start-up, so a
missing key leaves model tasks "not evaluated" instead of stopping the process (rule 8).
"""

from __future__ import annotations

import logging
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final, Protocol

import anthropic
import pydantic
from django.conf import settings

from apps.llm.models import CallOutcome

logger = logging.getLogger(__name__)

# Server-side refusal fallbacks, sent only when LLM_REFUSAL_FALLBACKS is on: the gateway spike
# decides whether LiteLLM forwards them.
FALLBACK_BETA = "server-side-fallback-2026-07-01"


WEB_SEARCH_TOOL: Final = "web_search_20260209"


@dataclass(frozen=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_creation_input_tokens: int = 0
    cache_read_input_tokens: int = 0
    # Searches the server-side web search made, each billed on top of the tokens.
    web_search_requests: int = 0


@dataclass(frozen=True)
class WebSearch:
    """The one tool a call may carry: a search held to the given sites."""

    domains: tuple[str, ...]
    max_uses: int = 3


class Cited(pydantic.BaseModel):
    """A passage the answer cites: the page's own words, as the API returns them."""

    url: str
    title: str = ""
    cited_text: str = ""


class SearchResult(pydantic.BaseModel):
    url: str
    title: str = ""


class SearchAnswer(pydantic.BaseModel):
    """What a call with web search answered, as the API returned it. Only ``text`` was written
    by the model; the citations and results come from the search itself."""

    text: str
    citations: list[Cited] = pydantic.Field(default_factory=list)
    results: list[SearchResult] = pydantic.Field(default_factory=list)
    searches: int = 0
    # A search that failed on Anthropic's side, by its error code ("max_uses_exceeded").
    search_errors: list[str] = pydantic.Field(default_factory=list)


@dataclass(frozen=True)
class GatewayRequest:
    model: str
    system: str
    content: str
    output: type[pydantic.BaseModel]
    effort: str
    max_tokens: int
    # Seconds, for a task whose answer is long enough to outlast LLM_TIMEOUT_SECONDS. A call
    # with its own timeout is made once: a retry would run past the worker's time limit.
    timeout: float | None = None
    # Set only for the office lookup (ADR 0057); its output is then SearchAnswer.
    web_search: WebSearch | None = None


@dataclass(frozen=True)
class GatewayResult:
    outcome: CallOutcome
    output: pydantic.BaseModel | None = None
    model: str = ""
    usage: Usage = field(default_factory=Usage)
    latency_ms: int | None = None
    # Machine-readable only: a status, an exception class or a refusal category.
    error: str = ""


class Gateway(Protocol):
    def run(self, request: GatewayRequest) -> GatewayResult: ...


def gateway_key() -> str | None:
    """The worker's gateway key, from LLM_GATEWAY_KEY or the file LLM_GATEWAY_KEY_FILE names."""
    value = os.environ.get("LLM_GATEWAY_KEY", "").strip()
    if value:
        return value
    path = os.environ.get("LLM_GATEWAY_KEY_FILE", "").strip()
    if path:
        try:
            return Path(path).read_text(encoding="utf-8").strip() or None
        except OSError:
            # A missing file is an unconfigured gateway, not a crash.
            return None
    return None


# Causes the gateway names only in an error's message, each needing a person to act: the API's
# own type for them is a plain invalid_request_error. Matched in lower case.
_CAUSES_IN_MESSAGE = (("credit balance is too low", "credit_balance_too_low"),)
_ERROR_TYPE = re.compile(r"[a-z_]{1,40}")


def status_error(error: anthropic.APIStatusError) -> str:
    """The status and, when the gateway says it, the cause: "http_400_credit_balance_too_low",
    "http_429_rate_limit_error", or "http_502" from a gateway that sent no error body. The
    message itself is not kept, since it can quote the request."""
    detail = error.body.get("error") if isinstance(error.body, dict) else None
    detail = detail if isinstance(detail, dict) else {}
    message = detail.get("message")
    message = message.lower() if isinstance(message, str) else ""
    cause = next((code for phrase, code in _CAUSES_IN_MESSAGE if phrase in message), None)
    if cause is None:
        kind = detail.get("type")
        cause = kind if isinstance(kind, str) and _ERROR_TYPE.fullmatch(kind) else None
    return f"http_{error.status_code}_{cause}" if cause else f"http_{error.status_code}"


def _usage(raw: Any) -> Usage:
    server_tools = getattr(raw, "server_tool_use", None)
    return Usage(
        input_tokens=raw.input_tokens or 0,
        output_tokens=raw.output_tokens or 0,
        cache_creation_input_tokens=raw.cache_creation_input_tokens or 0,
        cache_read_input_tokens=raw.cache_read_input_tokens or 0,
        web_search_requests=getattr(server_tools, "web_search_requests", 0) or 0,
    )


def _clip(value: Any, limit: int) -> str:
    return value[:limit] if isinstance(value, str) else ""


def search_answer(content: list[Any], searches: int) -> SearchAnswer:
    """The text the model wrote, with what the search itself returned: every passage cited and
    every result found. Text blocks are joined in order, since a citation splits the text."""
    text: list[str] = []
    citations: list[Cited] = []
    results: list[SearchResult] = []
    errors: list[str] = []
    for block in content:
        if block.type == "text":
            text.append(block.text)
            for citation in getattr(block, "citations", None) or []:
                if getattr(citation, "type", "") != "web_search_result_location":
                    continue
                citations.append(
                    Cited(
                        url=_clip(citation.url, 2000),
                        title=_clip(getattr(citation, "title", ""), 300),
                        cited_text=_clip(getattr(citation, "cited_text", ""), 1000),
                    )
                )
        elif block.type == "web_search_tool_result":
            found = block.content
            if isinstance(found, list):
                results.extend(
                    SearchResult(url=_clip(item.url, 2000), title=_clip(item.title, 300))
                    for item in found
                )
            else:
                errors.append(_clip(getattr(found, "error_code", "unknown"), 64))
    return SearchAnswer(
        text="".join(text)[:4000],
        citations=citations[:50],
        results=results[:50],
        searches=searches,
        search_errors=errors[:10],
    )


class AnthropicGateway:
    """Calls through LiteLLM's Anthropic-format endpoint with the official SDK."""

    def __init__(self, base_url: str, api_key: str, http_client: Any = None) -> None:
        self.client = anthropic.Anthropic(
            base_url=base_url,
            api_key=api_key,
            # The SDK's default is ten minutes with two retries; a hung call would hold a worker
            # for half an hour and look like nothing at all.
            timeout=settings.LLM_TIMEOUT_SECONDS,
            max_retries=1,
            http_client=http_client,
        )

    def _send(self, request: GatewayRequest) -> Any:
        system: Any = [
            # The stable part of the prompt, so it can be served from the cache.
            {"type": "text", "text": request.system, "cache_control": {"type": "ephemeral"}}
        ]
        messages: Any = [{"role": "user", "content": request.content}]
        arguments: dict[str, Any] = {
            "model": request.model,
            "max_tokens": request.max_tokens,
            "system": system,
            "messages": messages,
            "thinking": {"type": "adaptive"},
        }
        search = request.web_search
        if search is None:
            arguments["output_config"] = {
                "effort": request.effort,
                "format": {
                    "type": "json_schema",
                    "schema": anthropic.transform_schema(request.output),
                },
            }
        else:
            # No JSON asked for: the API refuses citations beside it, and they are the proof.
            arguments["output_config"] = {"effort": request.effort}
            arguments["tools"] = [
                {
                    "type": WEB_SEARCH_TOOL,
                    "name": "web_search",
                    "max_uses": search.max_uses,
                    "allowed_domains": list(search.domains),
                }
            ]
        client = (
            self.client.with_options(timeout=request.timeout, max_retries=0)
            if request.timeout is not None
            else self.client
        )
        if settings.LLM_REFUSAL_FALLBACKS:
            return client.beta.messages.create(
                **arguments, betas=[FALLBACK_BETA], fallbacks="default"
            )
        return client.messages.create(**arguments)

    def run(self, request: GatewayRequest) -> GatewayResult:
        started = time.monotonic()
        try:
            response = self._send(request)
        except anthropic.APITimeoutError:
            return GatewayResult(CallOutcome.ERROR, error="timeout")
        except anthropic.APIConnectionError:
            return GatewayResult(CallOutcome.ERROR, error="connection")
        except anthropic.APIStatusError as error:
            return GatewayResult(CallOutcome.ERROR, error=status_error(error))
        latency_ms = int((time.monotonic() - started) * 1000)
        model = response.model or request.model
        usage = _usage(response.usage)

        def finished(
            outcome: CallOutcome, *, error: str = "", output: pydantic.BaseModel | None = None
        ) -> GatewayResult:
            return GatewayResult(
                outcome, output=output, model=model, usage=usage, latency_ms=latency_ms, error=error
            )

        # The stop reason first: a declined or cut-off answer must not be read as an answer.
        if response.stop_reason == "refusal":
            category = getattr(response.stop_details, "category", None) or "unspecified"
            return finished(CallOutcome.REFUSED, error=f"refusal_{category}")
        if response.stop_reason == "max_tokens":
            return finished(CallOutcome.TRUNCATED, error="max_tokens")
        if request.web_search is not None:
            if response.stop_reason != "end_turn":
                # "pause_turn": the search loop stopped half-way; nothing it said is an answer.
                return finished(CallOutcome.INVALID, error=f"stop_{response.stop_reason}"[:64])
            answer = search_answer(response.content, usage.web_search_requests)
            return finished(
                CallOutcome.OK, output=request.output.model_validate(answer.model_dump())
            )

        text = next((block.text for block in response.content if block.type == "text"), None)
        if text is None:
            return finished(CallOutcome.INVALID, error="no_text")
        try:
            output = request.output.model_validate_json(text)
        except pydantic.ValidationError:
            return finished(CallOutcome.INVALID, error="schema")
        return finished(CallOutcome.OK, output=output)


def get_gateway() -> Gateway | None:
    """The configured gateway, or None when there is no URL or no key."""
    key = gateway_key()
    if not settings.LLM_GATEWAY_URL or not key:
        return None
    return AnthropicGateway(settings.LLM_GATEWAY_URL, key)
