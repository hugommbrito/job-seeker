"""What a call is estimated to cost, from its token counts.

An estimate for the owner's eyes; the gateway's budget is what actually stops spending. Prices
are USD per million tokens, from Anthropic's published list. A cache write costs 1.25 times the
input price (five-minute cache); a cache read is the reduced price the model lists.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from django.conf import settings


@dataclass(frozen=True)
class Price:
    input: Decimal
    output: Decimal
    cache_write: Decimal
    cache_read: Decimal


PRICES: dict[str, Price] = {
    "claude-opus-5-5": Price(
        input=Decimal("4.00"),
        output=Decimal("20.00"),
        cache_write=Decimal("5.00"),
        cache_read=Decimal("0.20"),
    ),
    # The candidates of ADR 0044. Haiku's prices are those for prompts under 100,000 tokens,
    # which every prompt here is.
    "claude-sonnet-5-5": Price(
        input=Decimal("2.00"),
        output=Decimal("10.00"),
        cache_write=Decimal("2.50"),
        cache_read=Decimal("0.10"),
    ),
    "claude-haiku-5-5": Price(
        input=Decimal("0.10"),
        output=Decimal("0.50"),
        cache_write=Decimal("0.125"),
        cache_read=Decimal("0.01"),
    ),
}

# Embedding models are priced on their input alone.
EMBEDDING_PRICES: dict[str, Decimal] = {
    "text-embedding-3-large": Decimal("0.13"),
    "text-embedding-3-small": Decimal("0.02"),
}

MILLION = Decimal(1_000_000)
# A web search is billed per search, on top of the tokens its results add: $10 a thousand.
WEB_SEARCH_PRICE = Decimal("0.01")


def estimate_embedding(model: str, tokens: int) -> Decimal | None:
    """What an embedding request cost; aliases are priced as EMBEDDING_PRICED_AS."""
    name = model.rsplit("/", 1)[-1]
    price = EMBEDDING_PRICES.get(name) or EMBEDDING_PRICES.get(settings.EMBEDDING_PRICED_AS)
    if price is None:
        return None
    return (tokens * price / MILLION).quantize(Decimal("0.000001"))


def model_behind(name: str) -> str:
    """The model a reported name stands for. The gateway answers with the alias it was asked
    for (`candidate-sonnet`), not the model behind it, so an alias is looked up in the gateway's
    configuration as the settings mirror it; any other name is returned without its prefix."""
    name = name.rsplit("/", 1)[-1]
    return settings.LLM_GATEWAY_ALIASES.get(name, name)


def price_for(model: str) -> Price | None:
    """The price of the model the gateway reported, through its alias when it reported one.
    A name the table does not list is priced as LLM_PRICED_AS."""
    return PRICES.get(model_behind(model)) or PRICES.get(settings.LLM_PRICED_AS)


def estimate(
    model: str,
    *,
    input_tokens: int,
    output_tokens: int,
    cache_write: int,
    cache_read: int,
    web_searches: int = 0,
) -> Decimal | None:
    price = price_for(model)
    if price is None:
        return None
    total = (
        input_tokens * price.input
        + output_tokens * price.output
        + cache_write * price.cache_write
        + cache_read * price.cache_read
    )
    tokens = total / MILLION
    return (tokens + web_searches * WEB_SEARCH_PRICE).quantize(Decimal("0.000001"))
