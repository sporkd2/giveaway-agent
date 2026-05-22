"""Shared domain models."""
from __future__ import annotations

import hashlib
from dataclasses import dataclass


@dataclass
class Giveaway:
    """A candidate giveaway discovered by a source adapter."""
    title: str
    url: str          # the page where one enters
    source: str       # "website" | "twitter" | ...
    raw_text: str = ""

    @property
    def id(self) -> str:
        """Stable id for dedupe — based on the entry URL (falls back to title)."""
        key = (self.url or self.title).strip().lower()
        return hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]
