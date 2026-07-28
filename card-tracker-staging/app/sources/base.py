"""SourceAdapter interface — §2c fallback C swaps in behind this."""
from __future__ import annotations

from abc import ABC, abstractmethod

from ..models import RawObservation


class SourceAdapter(ABC):
    name: str = "base"

    @abstractmethod
    def fetch(self, search_query: str) -> list[RawObservation]:
        """Return observations for one watchlist query. Must never raise for
        'no results'; raise SourceError only for access/transport failures so
        the pipeline can report scrape health loudly."""


class SourceError(Exception):
    """Loud failure: access denied, blocked, network down. Reported in digest."""
