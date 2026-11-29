"""The sources the app can read, by name.

Built once and stateless: everything a connector must remember between requests (its pacing,
its breaker) is a row in the database (`apps.sources.breaker`), so there is nothing here for two
processes to disagree about.
"""

from __future__ import annotations

from apps.sources.connectors.ashby import Ashby
from apps.sources.connectors.base import BoardSource
from apps.sources.connectors.greenhouse import Greenhouse
from apps.sources.connectors.lever import Lever

BOARD_SOURCES: dict[str, BoardSource] = {
    source.name: source for source in (Greenhouse(), Lever(), Ashby())
}
