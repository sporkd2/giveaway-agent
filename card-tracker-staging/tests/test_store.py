"""Idempotency guarantees from design §5 — the review's core demands."""
from app import models
from app.store import Store


def make_store() -> Store:
    return Store(":memory:")


def luka(store: Store) -> int:
    return store.get_or_create_card(models.Card(
        id=None, player="Luka Doncic", year="2018", brand_set="Panini Prizm",
        card_number="280", parallel="Base", grade="PSA 10", rookie_flag=True))


def obs(item_id: str, **kw) -> models.RawObservation:
    defaults = dict(id=None, source="ebay", source_item_id=item_id, kind="SOLD",
                    raw_title=f"title {item_id}", price_cents=100_000,
                    observed_date="2026-07-20")
    defaults.update(kw)
    return models.RawObservation(**defaults)


def test_card_get_or_create_never_duplicates():
    s = make_store()
    a = luka(s)
    b = luka(s)
    assert a == b
    assert len(s.all_cards()) == 1


def test_same_item_id_ingested_twice_is_one_row():
    s = make_store()
    assert s.add_observation(obs("123")) is True
    assert s.add_observation(obs("123", price_cents=999)) is False  # re-run no-op
    assert len(s.pending_observations()) == 1


def test_promotion_is_exactly_once():
    s = make_store()
    cid = luka(s)
    s.add_observation(obs("123"))
    o = s.pending_observations()[0]
    s.set_match(o["id"], cid, 0.95, models.OBS_MATCHED)
    assert s.promote_matched() == 1
    assert s.promote_matched() == 0            # second run promotes nothing
    assert len(s.sales_for_card(cid)) == 1


def test_crash_between_gather_and_match_loses_nothing():
    s = make_store()
    s.add_observation(obs("a"))
    s.add_observation(obs("b"))
    # "crash": nothing matched. Rows persist as PENDING for the next night.
    assert {r["source_item_id"] for r in s.pending_observations()} == {"a", "b"}


def test_match_cache_prefers_user_confirmed():
    s = make_store()
    cid = luka(s)
    s.add_observation(obs("1", raw_title="same title"))
    s.add_observation(obs("2", raw_title="same title"))
    rows = s.pending_observations()
    s.set_match(rows[0]["id"], cid, 0.85, models.OBS_MATCHED)
    s.set_match(rows[1]["id"], cid, 1.0, models.OBS_MATCHED, reviewed=True)
    hit = s.cached_match("same title")
    assert hit["card_id"] == cid
    assert hit["match_confidence"] == 1.0


def test_price_history_rerun_overwrites_not_duplicates():
    s = make_store()
    cid = luka(s)
    from app.models import PricePoint
    s.upsert_price_point(PricePoint(cid, "2026-07-20", 100_000, comp_count=5))
    s.upsert_price_point(PricePoint(cid, "2026-07-20", 110_000, comp_count=6))
    series = s.price_series(cid)
    assert len(series) == 1
    assert series[0]["market_value_cents"] == 110_000


def test_watch_upsert_reactivates():
    s = make_store()
    cid = luka(s)
    s.watch(cid, "luka prizm 280 psa 10")
    s.unwatch(cid)
    assert s.active_watchlist() == []
    s.watch(cid, "new query")
    wl = s.active_watchlist()
    assert len(wl) == 1
    assert wl[0]["search_query"] == "new query"
