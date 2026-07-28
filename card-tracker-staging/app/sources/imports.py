"""CSV / pasted-text import — the backbone source (§2).

Two-phase: preview() runs Claude normalization and returns rows for the
user to confirm (nothing written); commit() writes confirmed rows.
"""
from __future__ import annotations

from dataclasses import dataclass

from ..brain import Brain
from ..models import Card, InventoryItem
from ..store import Store


@dataclass
class ImportRow:
    player: str
    year: str
    brand_set: str
    card_number: str
    parallel: str
    grade: str
    quantity: int
    cost_cents: int
    acquired_date: str
    source: str
    confidence: float
    question: str | None


def preview(brain: Brain, raw_text: str) -> tuple[list[ImportRow], str]:
    """Normalize pasted text. Returns (rows, error). Writes nothing."""
    res = brain.normalize_import(raw_text)
    if not res.ok or not isinstance(res.data, list):
        return [], res.error or "normalization returned no rows"
    rows: list[ImportRow] = []
    for r in res.data:
        try:
            rows.append(ImportRow(
                player=str(r.get("player", "")).strip(),
                year=str(r.get("year", "")).strip(),
                brand_set=str(r.get("brand_set", "")).strip(),
                card_number=str(r.get("card_number") or "").strip(),
                parallel=str(r.get("parallel") or "Base").strip() or "Base",
                grade=str(r.get("grade", "RAW")).strip() or "RAW",
                quantity=int(r.get("quantity") or 1),
                cost_cents=int(r.get("cost_cents") or 0),
                acquired_date=str(r.get("acquired_date") or "").strip(),
                source=str(r.get("source") or "import").strip(),
                confidence=float(r.get("confidence") or 0.0),
                question=r.get("question") or None,
            ))
        except (TypeError, ValueError):
            continue
    return rows, ""


def commit(store: Store, rows: list[ImportRow], watch: bool = True) -> int:
    """Write confirmed rows: get-or-create card, add inventory, watchlist."""
    n = 0
    for r in rows:
        if not (r.player and r.year and r.brand_set):
            continue
        card_id = store.get_or_create_card(Card(
            id=None, player=r.player, year=r.year, brand_set=r.brand_set,
            card_number=r.card_number, parallel=r.parallel, grade=r.grade))
        store.add_inventory(InventoryItem(
            id=None, card_id=card_id, quantity=r.quantity,
            acquired_date=r.acquired_date, cost_basis_cents=r.cost_cents,
            source=r.source))
        if watch:
            card = store.get_card(card_id)
            query = _search_query(card)
            store.watch(card_id, query)
        n += 1
    return n


def _search_query(card) -> str:
    bits = [card["year"], card["brand_set"], card["player"]]
    if card["card_number"]:
        bits.append(f"#{card['card_number']}")
    if card["parallel"] and card["parallel"].lower() != "base":
        bits.append(card["parallel"])
    if card["grade"] and card["grade"] != "RAW":
        bits.append(card["grade"])
    return " ".join(str(b) for b in bits)
