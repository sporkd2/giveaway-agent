"""X / Twitter source adapter — STUB.

Disabled by default. X has no free official API and prohibits scraping, so this
ships as a no-op. To implement: supply API credentials, fetch the team handle's
recent posts, and hand giveaway-looking ones to brain.find_giveaways().
"""
from __future__ import annotations

import logging

from ..models import Giveaway
from .base import SourceAdapter

log = logging.getLogger(__name__)


class TwitterSource(SourceAdapter):
    name = "twitter"

    @property
    def enabled(self) -> bool:
        return bool(self.team_config.get("social", {}).get("twitter", {}).get("enabled"))

    def discover(self) -> list[Giveaway]:
        log.info("twitter adapter is a disabled stub — skipping")
        return []
