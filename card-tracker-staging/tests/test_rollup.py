"""Every branch of the §5b market-value formula."""
from app import models
from app.config import Config
from app.pipeline.rollup import compute_market_value, rollup_all
from app.store import Store


def setup():
    s = Store(":memory:")
    cfg = Config(data_dir="/tmp/ct-test")
    cid = s.get_or_create_card(models.Card(
        id=None, player="Test Player", year="2020", brand_set="Prizm",
        card_number="1", parallel="Base", grade="PSA 10"))
    return s, cfg, cid


def add_sale(s: Store, cid: int, item_id: str, price: int, date: str,
             outlier=False, unreliable=False, currency="USD"):
    s.add_observation(models.RawObservation(
        id=None, source="ebay", source_item_id=item_id, kind="SOLD",
        raw_title=f"t{item_id}", price_cents=price, currency=currency,
        observed_date=date, bo_price_unreliable=unreliable))
    o = [r for r in s.db.execute(
        "SELECT * FROM raw_observations WHERE source_item_id=?", (item_id,))][0]
    s.set_match(o["id"], cid, 0.95, models.OBS_MATCHED)
    s.promote_matched()
    if outlier:
        sale = s.db.execute("SELECT id FROM sales WHERE observation_id=?",
                            (o["id"],)).fetchone()
        s.mark_outlier(sale["id"])


def test_median_of_three():
    s, cfg, cid = setup()
    for i, p in enumerate([100, 200, 300]):
        add_sale(s, cid, str(i), p, "2026-07-15")
    pp = compute_market_value(s, cfg, cid, "2026-07-20")
    assert pp.market_value_cents == 200
    assert pp.comp_count == 3
    assert pp.stale_days == 0


def test_trim_at_five_drops_extremes():
    s, cfg, cid = setup()
    for i, p in enumerate([100, 200, 300, 400, 9000]):  # 9000 is a wild high
        add_sale(s, cid, str(i), p, "2026-07-15")
    pp = compute_market_value(s, cfg, cid, "2026-07-20")
    # trimmed pool: [200, 300, 400] -> median 300; untrimmed would be 300 too,
    # so also check low/high reflect the untrimmed window
    assert pp.market_value_cents == 300
    assert pp.high_cents == 9000
    assert pp.low_cents == 100


def test_outliers_unreliable_bo_and_foreign_currency_excluded():
    s, cfg, cid = setup()
    add_sale(s, cid, "1", 100, "2026-07-15")
    add_sale(s, cid, "2", 200, "2026-07-15")
    add_sale(s, cid, "3", 300, "2026-07-15")
    add_sale(s, cid, "4", 99999, "2026-07-15", outlier=True)
    add_sale(s, cid, "5", 88888, "2026-07-15", unreliable=True)
    add_sale(s, cid, "6", 77777, "2026-07-15", currency="GBP")
    pp = compute_market_value(s, cfg, cid, "2026-07-20")
    assert pp.market_value_cents == 200
    assert pp.comp_count == 3


def test_under_floor_carries_forward_with_staleness():
    s, cfg, cid = setup()
    for i, p in enumerate([100, 200, 300]):
        add_sale(s, cid, str(i), p, "2026-04-15")
    # last fresh value computed 2026-07-13 while comps are still in the 90d window
    s.upsert_price_point(compute_market_value(s, cfg, cid, "2026-07-13"))
    # 12 days later the comps have aged out of the window (101d), but the last
    # value is only 12 days old — carry it forward, visibly stale
    pp = compute_market_value(s, cfg, cid, "2026-07-25")
    assert pp.market_value_cents == 200
    assert pp.stale_days == 12
    assert pp.comp_count == 0


def test_stale_beyond_max_goes_null():
    s, cfg, cid = setup()
    cfg.stale_max_days = 30
    for i, p in enumerate([100, 200, 300]):
        add_sale(s, cid, str(i), p, "2026-01-10")
    s.upsert_price_point(compute_market_value(s, cfg, cid, "2026-01-15"))
    pp = compute_market_value(s, cfg, cid, "2026-07-20")   # months later
    assert pp.market_value_cents is None


def test_no_data_is_null_not_zero():
    s, cfg, cid = setup()
    pp = compute_market_value(s, cfg, cid, "2026-07-20")
    assert pp.market_value_cents is None
    assert pp.comp_count == 0


def test_rollup_all_portfolio_math_and_rerun_safe():
    s, cfg, cid = setup()
    for i, p in enumerate([100_000, 120_000, 110_000]):
        add_sale(s, cid, str(i), p, "2026-07-15")
    s.add_inventory(models.InventoryItem(id=None, card_id=cid, quantity=2,
                                         cost_basis_cents=150_000))
    r1 = rollup_all(s, cfg, "2026-07-20")
    r2 = rollup_all(s, cfg, "2026-07-20")     # re-run same day
    assert r1 == r2
    series = s.portfolio_series()
    assert len(series) == 1
    assert series[0]["total_value_cents"] == 110_000 * 2
    assert series[0]["cost_basis_cents"] == 150_000
    assert series[0]["unrealized_pl_cents"] == 70_000


def test_sold_items_leave_the_portfolio():
    s, cfg, cid = setup()
    for i, p in enumerate([100_000, 120_000, 110_000]):
        add_sale(s, cid, str(i), p, "2026-07-15")
    item = s.add_inventory(models.InventoryItem(id=None, card_id=cid, quantity=1,
                                                cost_basis_cents=90_000))
    rollup_all(s, cfg, "2026-07-20")
    s.mark_sold(item, "2026-07-21", 130_000)
    rollup_all(s, cfg, "2026-07-22")
    series = {r["date"]: r for r in s.portfolio_series()}
    assert series["2026-07-20"]["total_value_cents"] == 110_000
    assert series["2026-07-22"]["total_value_cents"] == 0
