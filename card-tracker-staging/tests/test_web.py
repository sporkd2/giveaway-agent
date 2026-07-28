"""Web smoke tests via TestClient against a seeded temp DB."""
import os
import tempfile

import pytest
from fastapi.testclient import TestClient

from app import models
from app.config import Config
from app.pipeline.rollup import rollup_all
from app.store import Store
from app.web.server import create_app


@pytest.fixture()
def client(tmp_path):
    cfg = Config(data_dir=tmp_path, brain_mode="mock")
    s = Store(cfg.db_path)
    cid = s.get_or_create_card(models.Card(
        id=None, player="Luka Doncic", year="2018", brand_set="Panini Prizm",
        card_number="280", parallel="Base", grade="PSA 10", rookie_flag=True))
    s.watch(cid, "2018 prizm luka 280 psa 10")
    s.add_inventory(models.InventoryItem(id=None, card_id=cid, quantity=2,
                                         cost_basis_cents=164_000,
                                         acquired_date="2026-05-01"))
    for i, (price, day) in enumerate([(118_000, "10"), (124_000, "12"),
                                      (121_000, "15"), (126_000, "18")]):
        s.add_observation(models.RawObservation(
            id=None, source="ebay", source_item_id=str(i), kind="SOLD",
            raw_title=f"Luka Prizm 280 PSA 10 #{i}", price_cents=price,
            observed_date=f"2026-07-{day}"))
        o = s.pending_observations()[0]
        s.set_match(o["id"], cid, 0.95, models.OBS_MATCHED)
        s.promote_matched()
    # one low-confidence row for the review queue
    s.add_observation(models.RawObservation(
        id=None, source="ebay", source_item_id="99", kind="SOLD",
        raw_title="2018 Prizm Luka SILVER #280 PSA 10", price_cents=490_000,
        observed_date="2026-07-19"))
    o = s.pending_observations()[0]
    s.set_match(o["id"], cid, 0.54, models.OBS_NEEDS_REVIEW)
    rollup_all(s, cfg, "2026-07-19")
    rollup_all(s, cfg, "2026-07-20")
    s.close()
    return TestClient(create_app(cfg)), cid


PAGES = ["/", "/inventory", "/comps", "/comps?q=Luka", "/alerts", "/add",
         "/import", "/ingest"]


@pytest.mark.parametrize("path", PAGES)
def test_page_renders(client, path):
    c, cid = client
    r = c.get(path)
    assert r.status_code == 200, f"{path} -> {r.status_code}"


def test_card_detail_and_watch_toggle(client):
    c, cid = client
    assert c.get(f"/card/{cid}").status_code == 200
    r = c.post(f"/card/{cid}/watch", data={"on": "0"}, follow_redirects=False)
    assert r.status_code == 303


def test_review_confirm_promotes(client):
    c, cid = client
    r = c.post("/review/5", data={"action": "confirm", "card_id": str(cid)},
               follow_redirects=False)
    assert r.status_code == 303


def test_alert_add(client):
    c, cid = client
    r = c.post("/alerts/add", data={"card_id": cid, "rule_type": "MOVE_PCT",
                                    "threshold": "5"}, follow_redirects=False)
    assert r.status_code == 303
    assert "Overnight move" in c.get("/alerts").text


def test_empty_db_pages_dont_crash(tmp_path):
    cfg = Config(data_dir=tmp_path / "empty", brain_mode="mock")
    c = TestClient(create_app(cfg))
    for path in PAGES:
        assert c.get(path).status_code == 200
