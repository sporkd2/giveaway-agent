"""Dataclasses mirroring the schema in docs/CARD_TRACKER_DESIGN.md §5."""
from __future__ import annotations

from dataclasses import dataclass, field


# raw_observations.status
OBS_PENDING = "PENDING"
OBS_MATCHED = "MATCHED"
OBS_NEEDS_REVIEW = "NEEDS_REVIEW"
OBS_REJECTED = "REJECTED"

# raw_observations.kind
KIND_SOLD = "SOLD"
KIND_ACTIVE = "ACTIVE"

# inventory_items.status
INV_HELD = "HELD"
INV_LISTED = "LISTED"
INV_SOLD = "SOLD"


@dataclass
class Card:
    id: int | None
    player: str
    year: str
    brand_set: str
    card_number: str
    parallel: str  # 'Base' when none
    grade: str     # 'RAW', 'PSA 10', ...
    variation: str = ""
    sport: str = ""
    rookie_flag: bool = False
    image_url: str = ""
    canonical_title: str = ""

    def natural_key(self) -> tuple:
        return (self.player, self.year, self.brand_set, self.card_number,
                self.parallel, self.grade)

    def derive_title(self) -> str:
        bits = [self.year, self.brand_set, f"#{self.card_number}", self.player]
        if self.rookie_flag:
            bits.append("RC")
        if self.parallel and self.parallel.lower() != "base":
            bits.append(f"— {self.parallel}")
        bits.append(f"— {self.grade}")
        return " ".join(bits)


@dataclass
class RawObservation:
    id: int | None
    source: str            # 'ebay'
    source_item_id: str
    kind: str              # SOLD | ACTIVE
    raw_title: str
    price_cents: int
    currency: str = "USD"
    bo_flag: bool = False
    bo_price_unreliable: bool = False
    observed_date: str = ""   # ISO date
    listing_url: str = ""
    screenshot_path: str = ""
    card_id: int | None = None
    match_confidence: float | None = None
    status: str = OBS_PENDING
    reviewed_by_user: bool = False


@dataclass
class InventoryItem:
    id: int | None
    card_id: int
    quantity: int = 1
    acquired_date: str = ""
    cost_basis_cents: int = 0
    source: str = ""
    status: str = INV_HELD
    sold_date: str = ""
    sold_price_cents: int = 0
    notes: str = ""


@dataclass
class PricePoint:
    card_id: int
    date: str
    market_value_cents: int | None
    low_cents: int | None = None
    high_cents: int | None = None
    comp_count: int = 0
    stale_days: int = 0


@dataclass
class AlertRule:
    id: int | None
    card_id: int
    rule_type: str          # MOVE_PCT | VALUE_ABOVE | VALUE_BELOW
    threshold: float        # pct for MOVE_PCT, cents for VALUE_*
    active: bool = True
    last_fired: str = ""


@dataclass
class IngestRun:
    id: int | None
    started_at: str
    finished_at: str = ""
    cards_processed: int = 0
    comps_added: int = 0
    llm_calls: int = 0
    llm_tokens: int = 0
    errors: str = ""
    status: str = "RUNNING"  # RUNNING | OK | FAILED | PARTIAL
