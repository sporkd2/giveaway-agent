"""Facebook source adapter — STUB.

Disabled by default. Page access needs the Meta Graph API with app review. To
implement: fetch the team page's recent posts via the Graph API, then route
candidate posts through brain.find_giveaways().
"""
from __future__ import annotations

import logging

from ..models import Giveaway
from .base import SourceAdapter

log = logging.getLogger(__name__)


class FacebookSource(SourceAdapter):
    name = "facebook"

    @property
    def enabled(self) -> bool:
        return bool(self.team_config.get("social", {}).get("facebook", {}).get("enabled"))

    def discover(self) -> list[Giveaway]:
        log.info("facebook adapter is a disabled stub — skipping")
        return []
