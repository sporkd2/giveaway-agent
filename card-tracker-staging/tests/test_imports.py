"""Import preview/commit with mock brain."""
from app.brain import Brain
from app.config import Config
from app.sources.imports import commit, preview
from app.store import Store


def test_preview_then_commit_creates_cards_inventory_watchlist():
    cfg = Config(data_dir="/tmp/ct-test", brain_mode="mock")
    brain = Brain(cfg, mock_responses=[[
        {"player": "Luka Doncic", "year": "2018", "brand_set": "Panini Prizm",
         "card_number": "280", "parallel": "Base", "grade": "PSA 10",
         "quantity": 1, "cost_cents": 81250, "acquired_date": "2026-07-12",
         "source": "ebay", "confidence": 0.98, "question": None},
        {"player": "Caitlin Clark", "year": "2024", "brand_set": "Panini Prizm WNBA",
         "card_number": "92", "parallel": "Base", "grade": "RAW",
         "quantity": 4, "cost_cents": 6500, "acquired_date": "2026-05-02",
         "source": "import", "confidence": 0.97, "question": None},
        {"player": "V. Wembanyama", "year": "2023", "brand_set": "Panini Prizm",
         "card_number": "136", "parallel": "Silver", "grade": "PSA 10",
         "quantity": 1, "cost_cents": 52000, "acquired_date": "2026-03-01",
         "source": "import", "confidence": 0.61,
         "question": "Silver or Base? $520 fits Base better."},
    ]])
    rows, err = preview(brain, "some pasted mess")
    assert err == ""
    assert len(rows) == 3
    confident = [r for r in rows if r.confidence >= 0.8]
    assert len(confident) == 2                     # low-confidence row held back

    s = Store(":memory:")
    n = commit(s, confident)
    assert n == 2
    assert len(s.all_cards()) == 2
    inv = s.inventory()
    assert sum(i["quantity"] for i in inv) == 5
    wl = s.active_watchlist()
    assert len(wl) == 2
    assert all(w["search_query"] for w in wl)
