"""eBay Browse API — ACTIVE listings (asks). Free tier, 5k calls/day.

Owns its OAuth token lifecycle: client-credentials tokens live ~2h, and a
quiet-window run can outlive two of them, so we mint lazily and refresh on
expiry or 401 (review finding 7).
"""
from __future__ import annotations

import base64
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone

import httpx

from ..config import Config
from ..models import KIND_ACTIVE, RawObservation
from .base import SourceAdapter, SourceError

log = logging.getLogger(__name__)

OAUTH_URL = {
    "production": "https://api.ebay.com/identity/v1/oauth2/token",
    "sandbox": "https://api.sandbox.ebay.com/identity/v1/oauth2/token",
}
BROWSE_URL = {
    "production": "https://api.ebay.com/buy/browse/v1/item_summary/search",
    "sandbox": "https://api.sandbox.ebay.com/buy/browse/v1/item_summary/search",
}
SCOPE = "https://api.ebay.com/oauth/api_scope"


@dataclass
class EbayBrowseSource(SourceAdapter):
    cfg: Config
    name: str = "ebay"
    _token: str = ""
    _token_expiry: float = 0.0
    _client: httpx.Client = field(default_factory=lambda: httpx.Client(timeout=30))

    # ---------- token manager ----------

    def _mint_token(self) -> None:
        if not (self.cfg.ebay_app_id and self.cfg.ebay_cert_id):
            raise SourceError("EBAY_APP_ID / EBAY_CERT_ID not configured")
        basic = base64.b64encode(
            f"{self.cfg.ebay_app_id}:{self.cfg.ebay_cert_id}".encode()).decode()
        resp = self._client.post(
            OAUTH_URL[self.cfg.ebay_env],
            headers={"Authorization": f"Basic {basic}",
                     "Content-Type": "application/x-www-form-urlencoded"},
            data={"grant_type": "client_credentials", "scope": SCOPE},
        )
        if resp.status_code != 200:
            raise SourceError(f"eBay OAuth failed: {resp.status_code} {resp.text[:200]}")
        payload = resp.json()
        self._token = payload["access_token"]
        # refresh 5 min early
        self._token_expiry = time.time() + int(payload.get("expires_in", 7200)) - 300
        log.info("minted eBay app token, expires in %ss", payload.get("expires_in"))

    def _auth_header(self) -> dict:
        if not self._token or time.time() >= self._token_expiry:
            self._mint_token()
        return {"Authorization": f"Bearer {self._token}"}

    # ---------- fetch ----------

    def fetch(self, search_query: str) -> list[RawObservation]:
        params = {
            "q": search_query,
            "category_ids": "212",   # Sports Trading Cards
            "limit": "50",
            "filter": "buyingOptions:{FIXED_PRICE|AUCTION|BEST_OFFER}",
        }
        for attempt in (1, 2):
            resp = self._client.get(BROWSE_URL[self.cfg.ebay_env],
                                    headers=self._auth_header(), params=params)
            if resp.status_code == 401 and attempt == 1:
                self._token = ""            # expired mid-run — refresh and retry once
                continue
            break
        if resp.status_code != 200:
            raise SourceError(f"Browse search failed: {resp.status_code} {resp.text[:200]}")

        today = datetime.now(timezone.utc).date().isoformat()
        out: list[RawObservation] = []
        for item in resp.json().get("itemSummaries", []) or []:
            price = item.get("price") or {}
            try:
                cents = int(round(float(price.get("value", 0)) * 100))
            except (TypeError, ValueError):
                continue
            if cents <= 0:
                continue
            out.append(RawObservation(
                id=None, source=self.name,
                source_item_id=str(item.get("itemId", "")),
                kind=KIND_ACTIVE,
                raw_title=item.get("title", ""),
                price_cents=cents,
                currency=price.get("currency", "USD"),
                observed_date=today,
                listing_url=item.get("itemWebUrl", ""),
            ))
        return out
