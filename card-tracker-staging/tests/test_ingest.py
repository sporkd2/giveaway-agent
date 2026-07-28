"""End-to-end nightly run with mock brain + fake source; budget + resume."""
from app import models
from app.brain import Brain
from app.config import Config
from app.models import RawObservation
from app.pipeline.ingest import match, run_night
from app.sources.base import SourceAdapter, SourceError
from app.store import Store


class FakeSource(SourceAdapter):
    name = "ebay"

    def __init__(self, observations, fail=False):
        self.observations = observations
        self.fail = fail

    def fetch(self, search_query):
        if self.fail:
            raise SourceError("blocked (bot check page)")
        return self.observations


def setup():
    s = Store(":memory:")
    cfg = Config(data_dir="/tmp/ct-test", brain_mode="mock")
    cid = s.get_or_create_card(models.Card(
        id=None, player="Luka Doncic", year="2018", brand_set="Panini Prizm",
        card_number="280", parallel="Base", grade="PSA 10"))
    s.watch(cid, "2018 prizm luka doncic 280 psa 10")
    return s, cfg, cid


def sold_obs(item_id, title, price=124_000, date="2026-07-20"):
    return RawObservation(id=None, source="ebay", source_item_id=item_id,
                          kind="SOLD", raw_title=title, price_cents=price,
                          observed_date=date)


def test_full_night_happy_path():
    s, cfg, cid = setup()
    src = FakeSource([sold_obs("1", "Luka Prizm 280 PSA 10"),
                      sold_obs("2", "2018 Prizm Luka #280 PSA10 GEM"),
                      sold_obs("3", "Luka Doncic Prizm RC PSA 10")])
    brain = Brain(cfg, mock_responses=[[
        {"id": 1, "card_id": cid, "confidence": 0.95, "outlier_reason": None},
        {"id": 2, "card_id": cid, "confidence": 0.92, "outlier_reason": None},
        {"id": 3, "card_id": cid, "confidence": 0.55, "outlier_reason": None},
    ]])
    sent = []
    summary = run_night(s, brain, cfg, [src], notify=sent.append,
                        on_date="2026-07-21")
    assert summary["status"] == "OK"
    assert summary["comps_promoted"] == 2          # the 0.55 went to review
    assert summary["match"]["needs_review"] == 1
    assert len(s.review_queue()) == 1
    assert len(sent) == 1 and "review" in sent[0]
    # rollup happened: 2 comps < comp_min 3 -> no value yet, but point exists
    series = s.price_series(cid)
    assert len(series) == 1


def test_rerun_same_night_adds_nothing():
    s, cfg, cid = setup()
    src = FakeSource([sold_obs("1", "Luka Prizm 280 PSA 10")])
    brain = Brain(cfg, mock_responses=[
        [{"id": 1, "card_id": cid, "confidence": 0.95, "outlier_reason": None}],
        [],
    ])
    r1 = run_night(s, brain, cfg, [src], on_date="2026-07-21")
    r2 = run_night(s, brain, cfg, [src], on_date="2026-07-21")
    assert r1["comps_promoted"] == 1
    assert r2["comps_promoted"] == 0
    assert r2["new_observations"] == 0
    assert len(s.sales_for_card(cid)) == 1


def test_source_failure_is_loud_not_silent():
    s, cfg, cid = setup()
    brain = Brain(cfg)
    sent = []
    summary = run_night(s, brain, cfg, [FakeSource([], fail=True)],
                        notify=sent.append, on_date="2026-07-21")
    assert summary["status"] == "FAILED"
    assert summary["errors"]
    assert any("blocked" in e for e in summary["errors"])
    assert "⚠️" in sent[0]


def test_budget_exhaustion_defers_pending():
    s, cfg, cid = setup()
    cfg.nightly_llm_token_budget = 0     # already spent
    for i in range(5):
        s.add_observation(sold_obs(str(i), f"unique title {i}"))
    brain = Brain(cfg)
    stats = match(s, brain, cfg)
    assert stats["deferred"] == 5
    assert len(s.pending_observations()) == 5     # still PENDING for tomorrow


def test_cache_hit_skips_llm():
    s, cfg, cid = setup()
    s.add_observation(sold_obs("1", "Luka Prizm 280 PSA 10"))
    o = s.pending_observations()[0]
    s.set_match(o["id"], cid, 0.95, models.OBS_MATCHED)
    # same title arrives again with a new item id
    s.add_observation(sold_obs("2", "Luka Prizm 280 PSA 10"))
    brain = Brain(cfg)     # no mock responses queued — LLM would fail if called
    stats = match(s, brain, cfg)
    assert stats["cache_hits"] == 1
    assert brain.calls == 0


def test_outlier_rejection():
    s, cfg, cid = setup()
    s.add_observation(sold_obs("9", "LOT OF 5 Luka Prizm 280 PSA 10 🔥"))
    brain = Brain(cfg, mock_responses=[[
        {"id": 1, "card_id": None, "confidence": 0.9, "outlier_reason": "lot"},
    ]])
    stats = match(s, brain, cfg)
    assert stats["rejected"] == 1
    assert s.promote_matched() == 0
