"""Alert evaluation (§6 step 6) — v1 rules: MOVE_PCT, VALUE_ABOVE, VALUE_BELOW."""
from __future__ import annotations

from ..store import Store


def evaluate(store: Store, on_date: str) -> list[dict]:
    fired: list[dict] = []
    for rule in store.alert_rules(active_only=True):
        cur = store.latest_price(rule["card_id"])
        if cur is None or cur["market_value_cents"] is None:
            continue
        value = cur["market_value_cents"]
        title = rule["canonical_title"]
        text = None

        if rule["rule_type"] == "MOVE_PCT":
            prev = store.latest_price(rule["card_id"], before=cur["date"])
            if prev is None or not prev["market_value_cents"]:
                continue
            pct = (value - prev["market_value_cents"]) / prev["market_value_cents"] * 100
            if abs(pct) >= rule["threshold"]:
                text = f"{title}: {pct:+.1f}% overnight → ${value/100:,.0f}"
        elif rule["rule_type"] == "VALUE_ABOVE" and value >= rule["threshold"]:
            text = f"{title}: ${value/100:,.0f} ≥ ${rule['threshold']/100:,.0f} target"
        elif rule["rule_type"] == "VALUE_BELOW" and value <= rule["threshold"]:
            text = f"{title}: ${value/100:,.0f} ≤ ${rule['threshold']/100:,.0f} floor"

        if text and rule["last_fired"] != on_date:   # once per day max
            store.touch_alert(rule["id"], on_date)
            fired.append({"rule_id": rule["id"], "text": text})
    return fired
