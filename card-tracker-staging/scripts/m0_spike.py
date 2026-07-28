#!/usr/bin/env python3
"""M0 — the scrape-viability spike (design doc §2c / §9).

Run this ON THE NAS, one evening + 5 unattended nights, BEFORE trusting
the pipeline. It fetches eBay sold-search pages for the test cards, runs
the production parser, and appends a JSON line per night to
data/m0_results.jsonl. After 5 nights, run with --verdict.

    python -m scripts.m0_spike            # one night's fetch (cron/Task Scheduler)
    python -m scripts.m0_spike --verdict  # evaluate pass/fail after >= 5 runs

Pass criteria (§2c):
  - pages load without login/CAPTCHA on >= 4 of 5 nights, AND
  - accepted Best-Offer prices are extractable (not just struck asks).
Outcomes map to the fallback ladder: PASS -> build M2 as designed;
PARTIAL (pages OK, BO hidden) -> fallback A ships (already implemented:
bo_price_unreliable rows are excluded from medians); FAIL -> ladder B/C.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import load                      # noqa: E402
from app.sources.base import SourceError         # noqa: E402
from app.sources.ebay_sold import EbaySoldSource # noqa: E402

TEST_QUERIES = [
    "2018 panini prizm luka doncic 280 psa 10",
    "2023 panini prizm victor wembanyama 136 psa 10",
    "2018 topps chrome shohei ohtani 150 psa 9",
]

RESULTS = Path("data/m0_results.jsonl")


def one_night() -> None:
    cfg = load()
    src = EbaySoldSource(cfg)
    night = {"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
             "queries": []}
    for q in TEST_QUERIES:
        rec = {"query": q}
        try:
            rows = src.fetch(q)
            bo = [r for r in rows if r.bo_flag]
            rec.update(
                ok=True, rows=len(rows), bo_rows=len(bo),
                bo_reliable=len([r for r in bo if not r.bo_price_unreliable]),
                bo_unreliable=len([r for r in bo if r.bo_price_unreliable]),
            )
        except SourceError as exc:
            rec.update(ok=False, error=str(exc))
        night["queries"].append(rec)
        print(json.dumps(rec))
    RESULTS.parent.mkdir(parents=True, exist_ok=True)
    with RESULTS.open("a") as f:
        f.write(json.dumps(night) + "\n")
    print(f"\nrecorded night -> {RESULTS}")


def verdict() -> None:
    if not RESULTS.exists():
        print("no results yet — run the spike first")
        sys.exit(2)
    nights = [json.loads(line) for line in RESULTS.read_text().splitlines()]
    n = len(nights)
    ok_nights = sum(1 for nt in nights if all(q.get("ok") for q in nt["queries"]))
    bo_total = sum(q.get("bo_rows", 0) for nt in nights for q in nt["queries"])
    bo_reliable = sum(q.get("bo_reliable", 0) for nt in nights for q in nt["queries"])

    print(f"nights recorded : {n}")
    print(f"clean-access    : {ok_nights}/{n}")
    print(f"best-offer rows : {bo_total} seen, {bo_reliable} with usable price")
    if n < 5:
        print(f"\n→ keep going: need 5 nights, have {n}")
        sys.exit(2)

    access_ok = ok_nights >= 4
    bo_ok = bo_total > 0 and bo_reliable / max(bo_total, 1) >= 0.5
    if access_ok and bo_ok:
        print("\nVERDICT: PASS — build M2 as designed; BO prices are capturable.")
    elif access_ok:
        print("\nVERDICT: PARTIAL — access fine, accepted-BO prices mostly hidden."
              "\nShip fallback A (already implemented): unreliable BO rows are"
              " stored + flagged and excluded from medians; auction/fixed sales"
              " carry the market value.")
    else:
        print("\nVERDICT: FAIL — access blocked. Ladder B: drop cadence to every"
              " 2-3 nights, randomize times, keep the residential IP; re-run the"
              " spike for two weeks. If still failing, ladder C: paid sold-data"
              " API behind sources/base.SourceAdapter.")
    sys.exit(0 if access_ok else 1)


if __name__ == "__main__":
    if "--verdict" in sys.argv:
        verdict()
    else:
        one_night()
