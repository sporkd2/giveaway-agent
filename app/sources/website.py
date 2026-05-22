"""Website source adapter: fetch configured pages, let the brain extract giveaways."""
from __future__ import annotations

import logging

import httpx
from bs4 import BeautifulSoup

from ..models import Giveaway
from .base import SourceAdapter

log = logging.getLogger(__name__)

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (compatible; giveaway-agent/1.0; personal use; "
        "+https://github.com/)"
    )
}


class WebsiteSource(SourceAdapter):
    name = "website"

    @property
    def enabled(self) -> bool:
        return bool(self.team_config.get("website", {}).get("enabled"))

    def _fetch_text(self, url: str) -> str:
        resp = httpx.get(url, headers=_HEADERS, follow_redirects=True, timeout=30)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
        for tag in soup(["script", "style", "noscript"]):
            tag.decompose()
        return soup.get_text(separator="\n", strip=True)

    def discover(self) -> list[Giveaway]:
        cfg = self.team_config.get("website", {})
        keywords = cfg.get("keywords", [])
        found: list[Giveaway] = []
        for url in cfg.get("urls", []):
            try:
                text = self._fetch_text(url)
            except Exception as exc:  # noqa: BLE001 - one bad URL shouldn't kill the poll
                log.warning("Failed to fetch %s: %s", url, exc)
                continue
            for g in self.brain.find_giveaways(url, text, keywords):
                title = (g.get("title") or "").strip()
                entry_url = (g.get("entry_url") or url).strip()
                if title:
                    found.append(
                        Giveaway(title=title, url=entry_url, source=self.name)
                    )
        return found
