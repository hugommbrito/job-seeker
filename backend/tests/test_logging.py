"""What must never reach a log, checked against what the libraries really write.

The code's own log lines are careful, but a library has its own. The HTTP client logs every
request's full address at INFO, and the Telegram bot's token is part of its address: found on
2026-11-29, when a test's captured log showed an address. The model SDK logs request bodies at
DEBUG.
"""

from __future__ import annotations

import logging

import anthropic
import httpx2
import pytest

from apps.llm.gateway import AnthropicGateway, GatewayRequest
from apps.notifications.telegram import TelegramBot
from apps.sources.http import PoliteClient

SECRET = "110201543:AAHdqTcvCH1vGWJxfSeofSAs0K5PALDsaw-test"


def _all_logs(caplog: pytest.LogCaptureFixture) -> str:
    return "\n".join(record.getMessage() for record in caplog.records)


def test_the_bots_token_is_not_logged_with_its_address(caplog):
    transport = httpx2.MockTransport(lambda _request: httpx2.Response(200, json={"ok": True}))
    bot = TelegramBot(SECRET, http=httpx2.Client(transport=transport))
    with caplog.at_level(logging.DEBUG):
        assert bot.send(1, "hello").ok
        bot.updates(0)
    assert SECRET not in _all_logs(caplog)


def test_a_key_in_a_query_string_is_not_logged(caplog):
    transport = httpx2.MockTransport(lambda _request: httpx2.Response(200, json={}))
    with caplog.at_level(logging.DEBUG):
        PoliteClient(transport=transport).get_json(
            "https://api.example.test/search", {"app_key": SECRET}
        )
    assert SECRET not in _all_logs(caplog)


def test_what_is_sent_to_the_model_is_not_logged_at_any_level(caplog):
    # At DEBUG the SDK logs the whole request body. The level is pinned for it by name, so an
    # operator who turns on LOG_LEVEL=DEBUG to chase a fault does not fill the log with CVs.
    client = anthropic.DefaultHttpxClient(
        transport=httpx2.MockTransport(lambda _request: httpx2.Response(500, json={}))
    )
    gateway = AnthropicGateway("http://gateway.test", SECRET, http_client=client)
    request = GatewayRequest(
        model="extractor",
        system="THE-SYSTEM-PROMPT",
        content="THE-POSTING-TEXT",
        output=type("Out", (anthropic.BaseModel,), {}),
        effort="low",
        max_tokens=100,
    )
    with caplog.at_level(logging.DEBUG):
        assert gateway.run(request).error == "http_500"
    logged = _all_logs(caplog)
    assert "THE-POSTING-TEXT" not in logged
    assert "THE-SYSTEM-PROMPT" not in logged
    assert SECRET not in logged


def test_the_library_is_silenced_by_name_in_the_settings(settings):
    # The two tests above pass only because of this; if the library is renamed again, they
    # fail first, and this says where to look.
    for name in ("httpx2", "anthropic"):
        assert settings.LOGGING["loggers"][name]["level"] == "WARNING"
        assert logging.getLogger(name).getEffectiveLevel() >= logging.WARNING
