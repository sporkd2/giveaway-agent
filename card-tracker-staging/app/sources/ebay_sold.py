"""eBay SOLD comps via Playwright — the scraping half (§2, §2c).

Design constraints honored here:
  - Selectors are isolated in one module and parsing is pure-function
    (`parse_sold_page`) so fixture tests survive markup drift analysis
    and the M0 spike reuses the exact same parser.
  - Best-Offer handling per §2c: if a listing shows "Best offer accepted"
    but only a struck-through price, we record that price with
    bo_price_unreliable=1 — excluded from medians, shown flagged.
  - Failure is LOUD: SourceError propagates to the run log + digest.
  - Screenshots saved per fetch as evidence.
"""
from __future__ import annotations

import logging
import random
import re
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote_plus

from ..config import Config
from ..models import KIND_SOLD, RawObservation
from .base import SourceAdapter, SourceError

log = logging.getLogger(__name__)

SOLD_URL = ("https://www.ebay.com/sch/i.html?_nkw={query}"
            "&_sacat=212&LH_Sold=1&LH_Complete=1&_sop=13&_ipg=60")

# --- parsing (pure; fixture-testable) -------------------------------------

ITEM_ID_RE = re.compile(r"/itm/(?:[^/]*/)?(\d{9,15})")
PRICE_RE = re.compile(r"\$\s*([\d,]+(?:\.\d{2})?)")
DATE_RE = re.compile(r"Sold\s+([A-Z][a-z]{2})\s+(\d{1,2}),\s+(\d{4})")
MONTHS = {m: i for i, m in enumerate(
    ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
     "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], start=1)}


def _to_cents(price_text: str) -> int | None:
    m = PRICE_RE.search(price_text or "")
    if not m:
        return None
    return int(round(float(m.group(1).replace(",", "")) * 100))


def _to_iso(sold_text: str) -> str:
    m = DATE_RE.search(sold_text or "")
    if not m:
        return datetime.now(timezone.utc).date().isoformat()
    mon, day, year = m.groups()
    return f"{year}-{MONTHS.get(mon, 1):02d}-{int(day):02d}"


def parse_sold_page(html: str) -> list[dict]:
    """Extract sold items from an eBay sold-search results page.

    Returns dicts: {item_id, title, price_cents, currency, sold_date,
                    url, bo_flag, bo_price_unreliable}.
    Selector strategy: eBay's sold results use `s-item` cards; we parse with
    BeautifulSoup on class prefixes to be resilient to suffix churn.
    """
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    out: list[dict] = []
    for card in soup.select("li.s-item, div.s-item"):
        link = card.select_one("a.s-item__link[href]")
        title_el = card.select_one(".s-item__title")
        price_el = card.select_one(".s-item__price")
        if not (link and title_el and price_el):
            continue
        m = ITEM_ID_RE.search(link["href"])
        if not m:
            continue
        title = title_el.get_text(" ", strip=True)
        if title.lower().startswith("shop on ebay"):   # template ghost row
            continue

        card_text = card.get_text(" ", strip=True)
        bo_flag = "best offer accepted" in card_text.lower()

        # Best-Offer reality (§2c): when accepted price is hidden, eBay strikes
        # the listed price (STRIKETHROUGH span). If the visible price is struck
        # and BO-accepted, the number is the ask, not the sale -> unreliable.
        struck = price_el.select_one(".STRIKETHROUGH, s, del") is not None
        cents = _to_cents(price_el.get_text(" ", strip=True))
        if cents is None:
            continue

        sold_el = card.select_one(".s-item__caption, .s-item__title--tag")
        out.append({
            "item_id": m.group(1),
            "title": title,
            "price_cents": cents,
            "currency": "USD" if "$" in price_el.get_text() else "OTHER",
            "sold_date": _to_iso(sold_el.get_text(" ", strip=True) if sold_el else ""),
            "url": link["href"].split("?")[0],
            "bo_flag": bo_flag,
            "bo_price_unreliable": bo_flag and struck,
        })
    return out


# --- fetching (Playwright) -------------------------------------------------

BLOCK_MARKERS = ("Pardon Our Interruption", "captcha", "Reference ID",
                 "Checking your browser", "denied")


@dataclass
class EbaySoldSource(SourceAdapter):
    cfg: Config
    name: str = "ebay"
    headless: bool = True

    def fetch(self, search_query: str) -> list[RawObservation]:
        html = self._fetch_html(search_query)
        low = html.lower()
        if any(mark.lower() in low for mark in BLOCK_MARKERS) and "s-item" not in low:
            raise SourceError("sold scrape looks blocked (bot check page)")
        rows = parse_sold_page(html)
        obs = [
            RawObservation(
                id=None, source=self.name, source_item_id=r["item_id"],
                kind=KIND_SOLD, raw_title=r["title"], price_cents=r["price_cents"],
                currency=r["currency"], observed_date=r["sold_date"],
                listing_url=r["url"], bo_flag=r["bo_flag"],
                bo_price_unreliable=r["bo_price_unreliable"],
            )
            for r in rows
        ]
        log.info("sold scrape %r -> %d rows", search_query, len(obs))
        return obs

    def _fetch_html(self, search_query: str) -> str:
        from playwright.sync_api import sync_playwright

        url = SOLD_URL.format(query=quote_plus(search_query))
        shot_dir = Path(self.cfg.screenshots_dir)
        shot_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        shot = shot_dir / f"sold-{stamp}-{quote_plus(search_query)[:40]}.png"

        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=self.headless)
                page = browser.new_page(
                    viewport={"width": 1366, "height": 900},
                    locale="en-US",
                )
                page.goto(url, wait_until="domcontentloaded", timeout=45_000)
                # settle + tiny human-ish jitter (sequential, low-volume posture)
                page.wait_for_timeout(1500 + int(random.random() * 1500))
                page.screenshot(path=str(shot), full_page=False)
                html = page.content()
                browser.close()
        except SourceError:
            raise
        except Exception as exc:  # playwright errors are transport failures
            raise SourceError(f"sold scrape failed for {search_query!r}: {exc}") from exc
        # polite spacing between queries is the caller's job (pipeline is sequential)
        time.sleep(1)
        return html
