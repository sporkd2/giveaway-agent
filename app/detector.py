"""Run enabled source adapters and filter out giveaways already seen."""
from __future__ import annotations

import logging

from .models import Giveaway
from .sources.base import SourceAdapter
from .sources.facebook import FacebookSource
from .sources.instagram import InstagramSource
from .sources.twitter import TwitterSource
from .sources.website import WebsiteSource
from .store import Store

log = logging.getLogger(__name__)

_ADAPTER_CLASSES = [WebsiteSource, TwitterSource, InstagramSource, FacebookSource]


class Detector:
    def __init__(self, team_config: dict, brain, settings, store: Store):
        self.store = store
        self.adapters: list[SourceAdapter] = []
        for cls in _ADAPTER_CLASSES:
            adapter = cls(team_config, brain, settings)
            if adapter.enabled:
                self.adapters.append(adapter)
                log.info("source enabled: %s", adapter.name)

    def find_new(self) -> list[Giveaway]:
        """Discover from all enabled sources; return only never-seen giveaways."""
        new: list[Giveaway] = []
        for adapter in self.adapters:
            for g in adapter.discover():
                if self.store.is_seen(g.id):
                    continue
                self.store.mark_seen(g.id, g.title, g.url, g.source)
                new.append(g)
                log.info("new giveaway: %s (%s)", g.title, g.url)
        return new
