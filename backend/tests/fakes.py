"""Stand-ins for the services the app reaches over the network. No test ever calls a real one."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from apps.llm.embeddings import Embedded, EmbeddingFailed
from apps.llm.gateway import GatewayRequest, GatewayResult


@dataclass
class FakeGateway:
    """Answers each request with the next scripted result, or with ``answer(request)``."""

    results: list[GatewayResult] = field(default_factory=list)
    answer: Callable[[GatewayRequest], GatewayResult] | None = None
    requests: list[GatewayRequest] = field(default_factory=list)

    def run(self, request: GatewayRequest) -> GatewayResult:
        self.requests.append(request)
        if self.answer is not None:
            return self.answer(request)
        return self.results.pop(0)


@dataclass
class FakeBot:
    """A Telegram bot that records what it would send and serves a scripted inbox."""

    inbox: list = field(default_factory=list)
    sent: list[tuple[int, str]] = field(default_factory=list)
    fail_with: str | None = None

    def send(self, chat_id: int, text: str):
        from apps.notifications.telegram import SendResult

        if self.fail_with:
            return SendResult(False, self.fail_with)
        self.sent.append((chat_id, text))
        return SendResult(True)

    def updates(self, offset: int):
        return [update for update in self.inbox if update.update_id >= offset]


@dataclass
class FakeMailer:
    """A mail server that records what it would send."""

    sent: list[tuple[str, str, str]] = field(default_factory=list)
    fail_with: str | None = None

    def send(self, to: str, subject: str, body: str):
        from apps.notifications.telegram import SendResult

        if self.fail_with:
            return SendResult(False, self.fail_with)
        self.sent.append((to, subject, body))
        return SendResult(True)


@dataclass
class FakePusher:
    """A push service that records what it would send, and can say a browser is gone."""

    sent: list[tuple[str, dict]] = field(default_factory=list)
    gone: set[str] = field(default_factory=set)
    fail_with: str | None = None

    def send(self, subscription: dict, payload: bytes):
        import json

        from apps.notifications.telegram import SendResult

        if subscription["endpoint"] in self.gone:
            return SendResult(False, "gone")
        if self.fail_with:
            return SendResult(False, self.fail_with)
        self.sent.append((subscription["endpoint"], json.loads(payload)))
        return SendResult(True)


@dataclass
class FakeEmbedder:
    """Vectors made from the words of a text, so that similar texts really are close.

    Each of ``vocabulary`` is one axis; a text's vector counts how often each word occurs in
    it, padded with zeros to ``dimensions``. Deterministic, and meaningful enough to test an
    ordering with.
    """

    vocabulary: tuple[str, ...] = ("analyst", "engineer", "sql", "python", "manager", "nurse")
    dimensions: int = 1536
    fail_with: str | None = None
    batches: list[list[str]] = field(default_factory=list)

    def embed(self, texts: list[str]) -> Embedded:
        self.batches.append(list(texts))
        if self.fail_with:
            raise EmbeddingFailed(self.fail_with)
        vectors = []
        for text in texts:
            words = text.lower().split()
            counted = [
                float(sum(word.strip(".,") == term for word in words)) for term in self.vocabulary
            ]
            # Never the zero vector, which has no direction to compare.
            vectors.append([*counted, 0.01, *([0.0] * (self.dimensions - len(counted) - 1))])
        return Embedded(vectors=vectors, model="text-embedding-3-large", tokens=10 * len(texts))
