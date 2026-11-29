"""Turning text into vectors: the OpenAI SDK, pointed at the same gateway as the model calls.

Used to order postings by how close they are to a person's tracks, which decides only which
ones are judged first: the verdict on a posting never comes from here.

Like the model gateway, this is behind a small interface so that tests and a server without the
alias use a fake, and a failure is an outcome, not an exception that loses work (rule 8).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Protocol

import openai
from django.conf import settings

from apps.llm.gateway import gateway_key

logger = logging.getLogger(__name__)

# A posting is title and description; past this it is truncated, which for ordering loses
# nothing that matters. The model's own limit is about four times this.
MAX_CHARS = 20_000


class EmbeddingFailed(Exception):
    """No vectors came back. ``reason`` is machine-readable."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class Embedded:
    vectors: list[list[float]]
    # What the gateway says produced them, and what it counted.
    model: str
    tokens: int


class Embedder(Protocol):
    def embed(self, texts: list[str]) -> Embedded:
        """One vector per text, in order. Raises ``EmbeddingFailed``."""
        ...


class GatewayEmbedder:
    def __init__(self, base_url: str, api_key: str, http_client: Any = None) -> None:
        self.client = openai.OpenAI(
            # The SDK expects the API's root, which on the gateway is under /v1.
            base_url=f"{base_url.rstrip('/')}/v1",
            api_key=api_key,
            timeout=settings.LLM_TIMEOUT_SECONDS,
            max_retries=1,
            http_client=http_client,
        )

    def embed(self, texts: list[str]) -> Embedded:
        try:
            response = self.client.embeddings.create(
                model=settings.EMBEDDING_ALIAS,
                input=[text[:MAX_CHARS] for text in texts],
                dimensions=settings.EMBEDDING_DIMENSIONS,
                encoding_format="float",
            )
        except openai.APITimeoutError as error:
            raise EmbeddingFailed("timeout") from error
        except openai.APIConnectionError as error:
            raise EmbeddingFailed("connection") from error
        except openai.APIStatusError as error:
            raise EmbeddingFailed(f"http_{error.status_code}") from error
        vectors = [list(item.embedding) for item in sorted(response.data, key=lambda d: d.index)]
        if len(vectors) != len(texts) or any(
            len(vector) != settings.EMBEDDING_DIMENSIONS for vector in vectors
        ):
            # A different size would be stored beside the others and compared with them.
            raise EmbeddingFailed("wrong_shape")
        return Embedded(
            vectors=vectors,
            model=response.model or settings.EMBEDDING_ALIAS,
            tokens=response.usage.total_tokens if response.usage else 0,
        )


def get_embedder() -> Embedder | None:
    """The configured embedder, or None when it is switched off or there is no gateway."""
    key = gateway_key()
    if not settings.EMBEDDINGS_ENABLED or not settings.LLM_GATEWAY_URL or not key:
        return None
    return GatewayEmbedder(settings.LLM_GATEWAY_URL, key)
