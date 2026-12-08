"""The model gateway, with every network call replaced: the SDK talks to a mock transport."""

from __future__ import annotations

import io
import json
import re
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import anthropic
import httpx2
import pydantic
import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.utils import timezone

from apps.accounts.models import Role
from apps.llm import config
from apps.llm import gateway as gateway_module
from apps.llm.config import spec_for
from apps.llm.gateway import (
    FALLBACK_BETA,
    AnthropicGateway,
    Cited,
    GatewayRequest,
    GatewayResult,
    SearchAnswer,
    SearchResult,
    Usage,
    WebSearch,
    gateway_key,
    get_gateway,
)
from apps.llm.models import CallOutcome, LlmCall, Origin
from apps.llm.pricing import estimate
from apps.llm.service import ModelTask, run_task
from apps.llm.spike import run_spike
from apps.notifications.models import Notification
from apps.tenancy.context import tenant_context
from tests.fakes import FakeGateway


class Answer(pydantic.BaseModel):
    city: str


def _gateway_aliases() -> list[str]:
    """The model names in the gateway's configuration, read without a YAML parser."""
    config = Path(__file__).resolve().parents[2] / "infra" / "litellm" / "config.yaml"
    return re.findall(r"^\s*- model_name: (\S+)$", config.read_text(), flags=re.MULTILINE)


TASK = ModelTask(name="extractor", prompt_version="test-v1", system="Find the city.", output=Answer)


def message(text='{"city": "Toronto"}', *, stop_reason="end_turn", content=None, **usage):
    return {
        "id": "msg_test",
        "type": "message",
        "role": "assistant",
        "model": "claude-opus-5-5",
        "content": content if content is not None else [{"type": "text", "text": text}],
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "stop_details": usage.pop("stop_details", None),
        "usage": {
            "input_tokens": 100,
            "output_tokens": 20,
            "cache_creation_input_tokens": 0,
            "cache_read_input_tokens": 0,
            **usage,
        },
    }


def mocked(handler) -> AnthropicGateway:
    client = anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(handler))
    return AnthropicGateway("http://gateway.test", "test-key", http_client=client)


def request(**overrides) -> GatewayRequest:
    fields = {
        "model": "extractor",
        "system": "Find the city.",
        "content": "<posting>The office is in Toronto.</posting>",
        "output": Answer,
        "effort": "low",
        "max_tokens": 16000,
        **overrides,
    }
    return GatewayRequest(**fields)


# --- The gateway itself


def test_the_request_asks_for_what_the_plan_says():
    seen = []

    def handler(http_request):
        seen.append(http_request)
        return httpx2.Response(200, json=message())

    result = mocked(handler).run(request())
    assert result.outcome == CallOutcome.OK
    assert result.output == Answer(city="Toronto")
    assert result.usage == Usage(input_tokens=100, output_tokens=20)

    sent = seen[0]
    assert sent.url.path == "/v1/messages"
    # SDK 2.x sends the key as a bearer token, which LiteLLM accepts like x-api-key.
    assert "test-key" in (sent.headers.get("authorization", "") + sent.headers.get("x-api-key", ""))
    body = json.loads(sent.content)
    assert body["model"] == "extractor"
    assert body["thinking"] == {"type": "adaptive"}
    assert body["output_config"]["effort"] == "low"
    assert body["output_config"]["format"]["type"] == "json_schema"
    assert body["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert body["messages"] == [
        {"role": "user", "content": "<posting>The office is in Toronto.</posting>"}
    ]
    # No sampling parameters, and nothing that would let the model act.
    for absent in ("temperature", "top_p", "top_k", "tools", "tool_choice"):
        assert absent not in body


@pytest.mark.parametrize(
    ("response", "outcome", "error"),
    [
        (
            message(
                "",
                stop_reason="refusal",
                content=[],
                stop_details={"type": "refusal", "category": "cyber"},
            ),
            CallOutcome.REFUSED,
            "refusal_cyber",
        ),
        (message('{"city": "Tor', stop_reason="max_tokens"), CallOutcome.TRUNCATED, "max_tokens"),
        (message('{"town": "Toronto"}'), CallOutcome.INVALID, "schema"),
        (message("not json at all"), CallOutcome.INVALID, "schema"),
        (
            message(content=[{"type": "thinking", "thinking": "", "signature": "x"}]),
            CallOutcome.INVALID,
            "no_text",
        ),
    ],
)
def test_the_stop_reason_is_read_before_the_answer(response, outcome, error):
    result = mocked(lambda _request: httpx2.Response(200, json=response)).run(request())
    assert result.outcome == outcome
    assert result.error == error
    assert result.output is None


def searched(text="ADDRESS: 1 Example Street, Toronto", cited="Visit 1 Example Street, Toronto"):
    """What the API answers to a call with web search: the search, its results, and the text,
    split where it cites a passage."""
    return [
        {"type": "server_tool_use", "id": "srv_1", "name": "web_search", "input": {"query": "q"}},
        {
            "type": "web_search_tool_result",
            "tool_use_id": "srv_1",
            "content": [
                {
                    "type": "web_search_result",
                    "url": "https://example.com/contact",
                    "title": "Contact",
                    "encrypted_content": "e",
                    "page_age": None,
                }
            ],
        },
        {"type": "text", "text": "ADDRESS: "},
        {
            "type": "text",
            "text": text.removeprefix("ADDRESS: "),
            "citations": [
                {
                    "type": "web_search_result_location",
                    "url": "https://example.com/contact",
                    "title": "Contact",
                    "encrypted_index": "i",
                    "cited_text": cited,
                }
            ],
        },
    ]


def test_a_call_with_web_search_carries_that_one_tool_and_keeps_what_the_search_returned():
    seen = []

    def handler(http_request):
        seen.append(json.loads(http_request.content))
        return httpx2.Response(
            200, json=message(content=searched(), server_tool_use={"web_search_requests": 2})
        )

    search = WebSearch(domains=("example.com",), max_uses=3)
    result = mocked(handler).run(request(output=SearchAnswer, web_search=search))
    body = seen[0]
    assert body["tools"] == [
        {
            "type": "web_search_20260209",
            "name": "web_search",
            "max_uses": 3,
            "allowed_domains": ["example.com"],
        }
    ]
    # No JSON is asked for: the API refuses citations beside it, and they are the proof.
    assert body["output_config"] == {"effort": "low"}
    assert result.outcome == CallOutcome.OK
    assert result.usage.web_search_requests == 2
    assert result.output == SearchAnswer(
        text="ADDRESS: 1 Example Street, Toronto",
        citations=[
            Cited(
                url="https://example.com/contact",
                title="Contact",
                cited_text="Visit 1 Example Street, Toronto",
            )
        ],
        results=[SearchResult(url="https://example.com/contact", title="Contact")],
        searches=2,
    )


def test_a_search_that_stopped_half_way_or_failed_is_said_so():
    search = WebSearch(domains=("example.com",))
    paused = message(content=searched(), stop_reason="pause_turn")
    result = mocked(lambda _r: httpx2.Response(200, json=paused)).run(
        request(output=SearchAnswer, web_search=search)
    )
    assert (result.outcome, result.error, result.output) == (
        CallOutcome.INVALID,
        "stop_pause_turn",
        None,
    )

    failed = [
        {
            "type": "web_search_tool_result",
            "tool_use_id": "srv_1",
            "content": {"type": "web_search_tool_result_error", "error_code": "max_uses_exceeded"},
        },
        {"type": "text", "text": "NOT FOUND"},
    ]
    result = mocked(lambda _r: httpx2.Response(200, json=message(content=failed))).run(
        request(output=SearchAnswer, web_search=search)
    )
    assert result.outcome == CallOutcome.OK
    assert result.output.search_errors == ["max_uses_exceeded"]
    assert (result.output.text, result.output.citations) == ("NOT FOUND", [])
    # A failed call was still billed, so its usage is kept.
    assert result.usage.input_tokens == 100


def test_errors_are_outcomes_not_exceptions():
    failing = mocked(lambda _request: httpx2.Response(500, json={"error": {"type": "api_error"}}))
    assert failing.run(request()).error == "http_500_api_error"

    def unreachable(_request):
        raise httpx2.ConnectError("refused")

    result = mocked(unreachable).run(request())
    assert result.outcome == CallOutcome.ERROR
    assert result.error == "connection"


def test_an_error_keeps_the_cause_the_gateway_names_but_not_its_message():
    # What LiteLLM passes on when the Anthropic account has no credit left: the API's type is a
    # plain invalid_request_error, so the cause is read from the message.
    no_credit = {
        "type": "error",
        "error": {
            "type": "invalid_request_error",
            "message": "litellm.BadRequestError: AnthropicException - "
            '{"type":"error","error":{"type":"invalid_request_error","message":"Your credit '
            'balance is too low to access the Anthropic API."}}',
        },
    }
    result = mocked(lambda _request: httpx2.Response(400, json=no_credit)).run(request())
    assert (result.outcome, result.error) == (CallOutcome.ERROR, "http_400_credit_balance_too_low")

    # Otherwise the error's type, when it is a plain identifier; the message is never kept.
    spent = {"error": {"type": "budget_exceeded", "message": "Budget has been exceeded! 61 > 60"}}
    assert mocked(lambda _r: httpx2.Response(400, json=spent)).run(request()).error == (
        "http_400_budget_exceeded"
    )
    odd = {"error": {"type": "Not An Identifier <b>", "message": "Title: Data Analyst"}}
    assert mocked(lambda _r: httpx2.Response(400, json=odd)).run(request()).error == "http_400"
    assert mocked(lambda _r: httpx2.Response(502, text="Bad gateway")).run(request()).error == (
        "http_502"
    )


def test_a_task_with_its_own_timeout_is_tried_once(settings):
    seen = []

    def failing(http_request):
        seen.append(http_request)
        return httpx2.Response(500, json={"error": {"type": "api_error"}})

    # By default the SDK's timeout is the configured one, and a server error is retried once.
    assert mocked(failing).run(request()).error == "http_500_api_error"
    assert [sent.extensions["timeout"]["read"] for sent in seen] == [
        settings.LLM_TIMEOUT_SECONDS
    ] * 2

    # A task that allows itself minutes is not retried: twice that would outlast the worker's
    # limit, and the task would be killed with nothing recorded.
    seen.clear()
    assert mocked(failing).run(request(timeout=300.0)).error == "http_500_api_error"
    assert [sent.extensions["timeout"]["read"] for sent in seen] == [300.0]

    # With refusal fallbacks on, the call goes through another SDK method; the same holds.
    settings.LLM_REFUSAL_FALLBACKS = True
    seen.clear()
    mocked(failing).run(request(timeout=300.0))
    assert [sent.extensions["timeout"]["read"] for sent in seen] == [300.0]


def test_every_task_names_what_the_gateway_needs(settings):
    aliases = set(_gateway_aliases())
    for name, spec in settings.LLM_TASKS.items():
        assert spec["model"] in aliases, f"{name} asks for a model the gateway does not list"
        assert spec["effort"] in {"low", "medium", "high", "xhigh", "max"}
        assert spec["max_tokens"] > 0
        # Left to itself, the SDK refuses a request this large without streaming.
        assert spec["max_tokens"] <= 16000 or spec.get("timeout"), name
        if spec.get("timeout"):
            # A slow task raises its own limit; the worker's default would cut it off.
            assert spec["timeout"] > settings.LLM_TIMEOUT_SECONDS


def test_refusal_fallbacks_are_sent_only_when_switched_on(settings):
    seen = []

    def handler(http_request):
        seen.append(http_request)
        return httpx2.Response(200, json=message())

    mocked(handler).run(request())
    assert "fallbacks" not in json.loads(seen[-1].content)

    settings.LLM_REFUSAL_FALLBACKS = True
    mocked(handler).run(request())
    assert json.loads(seen[-1].content)["fallbacks"] == "default"
    assert FALLBACK_BETA in seen[-1].headers["anthropic-beta"]


def test_the_key_comes_from_the_environment_or_a_file(monkeypatch, tmp_path, settings):
    monkeypatch.delenv("LLM_GATEWAY_KEY", raising=False)
    monkeypatch.delenv("LLM_GATEWAY_KEY_FILE", raising=False)
    assert gateway_key() is None
    settings.LLM_GATEWAY_URL = "http://gateway.test"
    assert get_gateway() is None

    secret = tmp_path / "key"
    secret.write_text("from-a-file\n")
    monkeypatch.setenv("LLM_GATEWAY_KEY_FILE", str(secret))
    assert gateway_key() == "from-a-file"
    assert isinstance(get_gateway(), AnthropicGateway)

    # A mounted file that is not there is an unconfigured gateway, not a crash.
    monkeypatch.setenv("LLM_GATEWAY_KEY_FILE", str(tmp_path / "missing"))
    assert gateway_key() is None
    monkeypatch.setenv("LLM_GATEWAY_KEY", "from-the-environment")
    assert gateway_key() == "from-the-environment"
    settings.LLM_GATEWAY_URL = ""
    assert get_gateway() is None


def test_cost_estimate():
    cost = estimate(
        "claude-opus-5-5",
        input_tokens=1_000_000,
        output_tokens=100_000,
        cache_write=0,
        cache_read=0,
    )
    assert cost == Decimal("6.000000")
    # Each web search is billed on top of the tokens, at $10 a thousand.
    assert estimate(
        "claude-opus-5-5",
        input_tokens=1_000_000,
        output_tokens=100_000,
        cache_write=0,
        cache_read=0,
        web_searches=3,
    ) == Decimal("6.030000")
    # The gateway answers with the alias it was asked for: each is priced as the model behind it.
    assert estimate(
        "extractor", input_tokens=0, output_tokens=0, cache_write=0, cache_read=1_000_000
    ) == Decimal("0.200000")
    assert estimate(
        "candidate-sonnet",
        input_tokens=1_000_000,
        output_tokens=100_000,
        cache_write=0,
        cache_read=0,
    ) == Decimal("3.000000")
    assert estimate(
        "candidate-haiku", input_tokens=1_000_000, output_tokens=0, cache_write=0, cache_read=0
    ) == Decimal("0.100000")
    # A name neither the table nor the gateway lists is priced as the default model.
    assert estimate(
        "some-new-model", input_tokens=1_000_000, output_tokens=0, cache_write=0, cache_read=0
    ) == Decimal("4.000000")


# --- Running a task for a user


@pytest.fixture
def fake(monkeypatch):
    fake = FakeGateway()
    monkeypatch.setattr(gateway_module, "get_gateway", lambda: fake)
    return fake


def ok(city="Toronto") -> GatewayResult:
    return GatewayResult(
        CallOutcome.OK,
        output=Answer(city=city),
        model="claude-opus-5-5",
        usage=Usage(1000, 100),
        latency_ms=5,
    )


def _run(user, content="The office is in Toronto.", entity=("capture", 1), origin=Origin.ASKED):
    return run_task(user_id=user.pk, task=TASK, entity=entity, content=content, origin=origin)


@pytest.mark.django_db
def test_an_answer_is_stored_and_reused(make_user, fake):
    user = make_user()
    fake.results = [ok()]
    first = _run(user)
    assert first.outcome == CallOutcome.OK
    assert first.output == Answer(city="Toronto")
    assert not first.reused
    # The retry is free: no second call reaches the gateway.
    second = _run(user)
    assert second.reused
    assert second.output == Answer(city="Toronto")
    assert len(fake.requests) == 1
    assert fake.requests[0].effort == "low"
    with tenant_context(user.pk):
        call = LlmCall.objects.get()
    assert call.response == {"city": "Toronto"}
    assert call.estimated_cost_usd == Decimal("0.006000")
    assert call.prompt_version == "test-v1"


@pytest.mark.django_db
def test_a_different_input_is_a_new_call(make_user, fake):
    user = make_user()
    fake.results = [ok(), ok("Ottawa")]
    _run(user)
    assert _run(user, content="The office is in Ottawa.").output == Answer(city="Ottawa")
    assert len(fake.requests) == 2


@pytest.mark.django_db
def test_another_users_stored_answer_is_never_reused(make_user, fake):
    a, b = make_user(), make_user()
    fake.results = [ok(), ok()]
    _run(a)
    assert not _run(b).reused
    assert len(fake.requests) == 2


@pytest.mark.django_db
def test_a_failure_is_recorded_and_returned_not_raised(make_user, fake):
    user = make_user()
    fake.results = [
        GatewayResult(
            CallOutcome.REFUSED, model="claude-opus-5-5", usage=Usage(10, 0), error="refusal_cyber"
        )
    ]
    result = _run(user)
    assert result.outcome == CallOutcome.REFUSED
    assert result.output is None
    with tenant_context(user.pk):
        call = LlmCall.objects.get()
    assert call.error == "refusal_cyber"
    assert call.response is None


@pytest.mark.django_db
def test_no_gateway_leaves_the_work_not_evaluated(make_user, monkeypatch):
    monkeypatch.setattr(gateway_module, "get_gateway", lambda: None)
    user = make_user()
    result = _run(user)
    assert result.outcome == CallOutcome.UNAVAILABLE
    with tenant_context(user.pk):
        assert LlmCall.objects.get().outcome == CallOutcome.UNAVAILABLE


@pytest.mark.django_db
def test_owners_are_told_once_a_day_while_no_retry_can_fix_the_calls(make_user, fake, monkeypatch):
    owner = make_user(role=Role.OWNER)
    member = make_user()
    fake.answer = lambda _request: GatewayResult(
        CallOutcome.ERROR, error="http_400_credit_balance_too_low"
    )
    # A member's call fails as anyone's would: the owner is the one who can buy credit.
    assert _run(member, content="one").outcome == CallOutcome.ERROR
    _run(member, content="two")
    with tenant_context(owner.pk):
        (told,) = Notification.objects.filter(kind="gateway_blocked")
        assert told.title == "The Anthropic account has no credit left"
        assert told.link == "/operations/ai"
    with tenant_context(member.pk):
        assert not Notification.objects.filter(kind="gateway_blocked").exists()

    # An error the next attempt may not meet tells no one.
    fake.answer = lambda _request: GatewayResult(
        CallOutcome.ERROR, error="http_529_overloaded_error"
    )
    _run(member, content="three")
    # While it lasts, the owner is told again the next day.
    fake.answer = lambda _request: GatewayResult(
        CallOutcome.ERROR, error="http_400_credit_balance_too_low"
    )
    tomorrow = timezone.localdate() + timedelta(days=1)
    monkeypatch.setattr(timezone, "localdate", lambda: tomorrow)
    _run(member, content="four")
    with tenant_context(owner.pk):
        assert Notification.objects.filter(kind="gateway_blocked").count() == 2


@pytest.mark.django_db
def test_the_demo_account_never_reaches_the_model(make_user, fake):
    result = _run(make_user(role=Role.DEMO))
    assert result.outcome == CallOutcome.DENIED
    assert fake.requests == []


@pytest.mark.django_db
def test_the_daily_limit(make_user, fake, settings):
    settings.LLM_DAILY_CALLS_PER_USER = 2
    user = make_user()
    fake.answer = lambda _request: ok()
    _run(user, content="one")
    _run(user, content="two")
    assert _run(user, content="three").outcome == CallOutcome.OVER_BUDGET
    assert len(fake.requests) == 2
    # Calls older than a day no longer count.
    with tenant_context(user.pk):
        LlmCall.objects.update(created_at=timezone.now() - timedelta(days=2))
    assert _run(user, content="three").outcome == CallOutcome.OK


@pytest.mark.django_db
def test_a_tasks_own_limit_holds_its_calls_from_one_origin_and_not_the_other(make_user, fake):
    config.change("task:extractor", config.TaskSetting, {"automatic_per_day": 1})
    user = make_user()
    fake.answer = lambda _request: ok()
    assert _run(user, content="one", origin=Origin.AUTOMATIC).outcome == CallOutcome.OK
    held = _run(user, content="two", origin=Origin.AUTOMATIC)
    assert held.outcome == CallOutcome.OVER_BUDGET
    # What a person asks for is not held back by what the schedule used.
    assert _run(user, content="two", origin=Origin.ASKED).outcome == CallOutcome.OK
    assert len(fake.requests) == 2
    with tenant_context(user.pk):
        refused = LlmCall.objects.get(pk=held.call_id)
        assert (refused.origin, refused.error) == (Origin.AUTOMATIC, "over_task_limit")
        assert LlmCall.objects.filter(origin=Origin.ASKED).count() == 1


@pytest.mark.django_db
def test_the_accounts_limit_still_holds_what_a_person_asks_for(make_user, fake, settings):
    settings.LLM_DAILY_CALLS_PER_USER = 2
    config.change("task:extractor", config.TaskSetting, {"asked_per_day": 10})
    user = make_user()
    fake.answer = lambda _request: ok()
    _run(user, content="one", origin=Origin.AUTOMATIC)
    _run(user, content="two", origin=Origin.AUTOMATIC)
    result = _run(user, content="three", origin=Origin.ASKED)
    assert result.outcome == CallOutcome.OVER_BUDGET
    with tenant_context(user.pk):
        assert LlmCall.objects.get(pk=result.call_id).error == "over_budget"


@pytest.mark.django_db
def test_an_embedding_batch_is_not_counted_in_the_daily_limit(make_user, fake, settings):
    settings.LLM_DAILY_CALLS_PER_USER = 1
    user = make_user()
    with tenant_context(user.pk):
        LlmCall.objects.create(
            task="embedder",
            entity_type="embedding_batch",
            entity_id=64,
            prompt_version="embedder:1536",
            input_hash="batch",
            outcome=CallOutcome.OK,
        )
    fake.answer = lambda _request: ok()
    assert _run(user).outcome == CallOutcome.OK


@pytest.mark.django_db
def test_a_concurrent_duplicate_keeps_its_cost_and_the_first_answer(make_user, fake):
    user = make_user()

    # Simulates another run storing an answer between this run's lookup and its own store.
    def answer(_request):
        with tenant_context(user.pk):
            LlmCall.objects.create(
                task=TASK.name,
                entity_type="capture",
                entity_id=1,
                prompt_version=TASK.prompt_version,
                input_hash=_hash("The office is in Toronto."),
                outcome=CallOutcome.OK,
                response={"city": "First"},
                # The other run asked for the same alias and effort, as any run of this task does.
                alias="extractor",
                effort=spec_for(TASK.name).effort,
            )
        return ok("Second")

    fake.answer = answer
    result = _run(user)
    assert result.output == Answer(city="First")
    with tenant_context(user.pk):
        outcomes = sorted(LlmCall.objects.values_list("outcome", flat=True))
    assert outcomes == [CallOutcome.DUPLICATE, CallOutcome.OK]


def _hash(content: str) -> str:
    from apps.llm.service import input_hash

    return input_hash(TASK, content)


# --- The spike


SEARCHED_PAGE = "https://osmfoundation.org/wiki/Contact"
SEARCHED = [
    {"type": "server_tool_use", "id": "srvtoolu_1", "name": "web_search", "input": {"query": "q"}},
    {
        "type": "web_search_tool_result",
        "tool_use_id": "srvtoolu_1",
        "content": [
            {
                "type": "web_search_result",
                "url": SEARCHED_PAGE,
                "title": "Contact",
                "encrypted_content": "e",
                "page_age": None,
            }
        ],
    },
    {
        "type": "text",
        "text": json.dumps({"address": "1 Example Street", "source_url": SEARCHED_PAGE}),
        "citations": [
            {
                "type": "web_search_result_location",
                "url": SEARCHED_PAGE,
                "title": "Contact",
                "encrypted_index": "i",
                "cited_text": "1 Example Street",
            }
        ],
    },
]


def test_the_spike_passes_on_a_gateway_that_does_everything():
    calls = {"n": 0}

    def handler(http_request):
        body = json.loads(http_request.content)
        calls["n"] += 1
        if body.get("tools"):
            assert body["tools"][0]["type"] == "web_search_20260209"
            return httpx2.Response(
                200, json=message(content=SEARCHED, server_tool_use={"web_search_requests": 1})
            )
        if body.get("system"):
            # The second call with the long prefix reads it from the cache.
            read = 0 if calls["n"] == 2 else 4000
            return httpx2.Response(200, json=message("one", cache_read_input_tokens=read))
        if body.get("thinking"):
            return httpx2.Response(
                200,
                json=message(
                    content=[
                        {"type": "thinking", "thinking": "", "signature": "s"},
                        {"type": "text", "text": "yes"},
                    ]
                ),
            )
        return httpx2.Response(200, json=message())

    checks = run_spike(mocked(handler).client, "extractor")
    assert [(check.name, check.passed) for check in checks] == [
        ("structured output", True),
        ("prompt caching", True),
        ("adaptive thinking with effort", True),
        ("refusal fallbacks (not gating)", True),
        ("web search with citations (not gating)", True),
    ]
    assert checks[-1].detail == (
        "stop_reason=end_turn, searches=1, results=1, citations=1, from osmfoundation.org: 1"
    )


def test_the_spike_reports_what_the_gateway_lacks():
    def handler(http_request):
        body = json.loads(http_request.content)
        if "fallbacks" in body:
            return httpx2.Response(400, json={"error": {"type": "invalid_request_error"}})
        if body.get("tools"):
            # A gateway that drops the tool: the model answers from memory, with no search.
            return httpx2.Response(200, json=message("It is at 1 Example Street."))
        return httpx2.Response(200, json=message())

    checks = {check.name: check for check in run_spike(mocked(handler).client, "extractor")}
    assert checks["structured output"].passed
    assert not checks["prompt caching"].passed
    assert checks["prompt caching"].detail == "cache_read_input_tokens=[0, 0]"
    assert not checks["refusal fallbacks (not gating)"].passed
    assert checks["refusal fallbacks (not gating)"].gating is False
    searching = checks["web search with citations (not gating)"]
    assert (searching.passed, searching.gating) == (False, False)
    assert "searches=0, results=0, citations=0" in searching.detail


def test_the_spike_command_needs_a_gateway(monkeypatch, settings):
    monkeypatch.delenv("LLM_GATEWAY_KEY", raising=False)
    monkeypatch.delenv("LLM_GATEWAY_KEY_FILE", raising=False)
    settings.LLM_GATEWAY_URL = ""
    with pytest.raises(CommandError, match="No gateway configured"):
        call_command("llm_spike", stdout=io.StringIO())
