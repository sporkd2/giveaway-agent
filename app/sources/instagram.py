"""Instagram source adapter — STUB.

Disabled by default. No public API and scraping is ToS-restricted. To implement:
use the Meta Graph API for a business account you control, then route candidate
posts through brain.find_giveaways().
"""
from __future__ import annotations

import logging

from ..models import Giveaway
from .base import SourceAdapter

log = logging.getLogger(__name__)


class InstagramSource(SourceAdapter):
    name = "instagram"

    @property
    def enabled(self) -> bool:
        return bool(self.team_config.get("social", {}).get("instagram", {}).get("enabled"))

    def discover(self) -> list[Giveaway]:
        log.info("instagram adapter is a disabled stub — skipping")
        return []
