"""Nightly rollup: per-card market value (§5b) + portfolio total.

The formula is pinned and lives in exactly one place — here.
"""
from __future__ import annotations

import statistics
from datetime import date as date_cls, timedelta

from ..config import Config
from ..models import PricePoint
from ..store import Store


def compute_market_value(store: Store, cfg: Config, card_id: int,
                         on_date: str) -> PricePoint:
    """§5b: trimmed median of recent clean USD comps, with staleness carry-forward."""
    d = date_cls.fromisoformat(on_date)
    since = (d - timedelta(days=cfg.comp_window_days)).isoformat()

    rows = [
        r for r in store.sales_for_card(card_id, since=since)
        if not r["is_outlier"]
        and not r["bo_price_unreliable"]
        and r["currency"] == "USD"
        and r["sold_date"] <= on_date
    ][: cfg.comp_max]

    prices = [r["price_cents"] for r in rows]

    if len(prices) >= cfg.comp_min:
        pool = sorted(prices)
        if len(pool) >= cfg.trim_threshold:
            pool = pool[1:-1]  # drop single high + single low
        value = int(statistics.median(pool))
        return PricePoint(card_id=card_id, date=on_date, market_value_cents=value,
                          low_cents=min(prices), high_cents=max(prices),
                          comp_count=len(prices), stale_days=0)

    # Not enough comps: carry forward the last known value, aging it.
    prev = store.latest_price(card_id, before=on_date)
    if prev is not None and prev["market_value_cents"] is not None:
        prev_date = date_cls.fromisoformat(prev["date"])
        stale = prev["stale_days"] + (d - prev_date).days
        if stale <= cfg.stale_max_days:
            return PricePoint(card_id=card_id, date=on_date,
                              market_value_cents=prev["market_value_cents"],
                              low_cents=prev["low_cents"], high_cents=prev["high_cents"],
                              comp_count=len(prices), stale_days=stale)

    # No recent comps, nothing to carry — honest NULL.
    return PricePoint(card_id=card_id, date=on_date, market_value_cents=None,
                      comp_count=len(prices), stale_days=0)


def rollup_all(store: Store, cfg: Config, on_date: str) -> dict:
    """Recompute price_history for every tracked card + portfolio_history for on_date.

    PK-overwrite semantics: safe to re-run for the same date any number of times.
    """
    card_ids = {r["card_id"] for r in store.active_watchlist()}
    card_ids |= {r["card_id"] for r in store.inventory()}

    for cid in card_ids:
        store.upsert_price_point(compute_market_value(store, cfg, cid, on_date))

    total = 0
    basis = 0
    for item in store.inventory():
        if item["status"] == "SOLD":
            continue
        pp = store.latest_price(card_id=item["card_id"])
        if pp is not None and pp["market_value_cents"] is not None:
            total += pp["market_value_cents"] * item["quantity"]
        basis += item["cost_basis_cents"]
    store.upsert_portfolio_point(on_date, total, basis)
    return {"cards": len(card_ids), "total_value_cents": total,
            "cost_basis_cents": basis}
