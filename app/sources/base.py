"""Source adapter interface."""
from __future__ import annotations

from abc import ABC, abstractmethod

from ..models import Giveaway


class SourceAdapter(ABC):
    name: str = "base"

    def __init__(self, team_config: dict, brain, settings):
        self.team_config = team_config
        self.brain = brain
        self.settings = settings

    @property
    @abstractmethod
    def enabled(self) -> bool:
        """Whether this adapter should run, based on team config + credentials."""

    @abstractmethod
    def discover(self) -> list[Giveaway]:
        """Return current candidate giveaways. Dedupe happens downstream."""
