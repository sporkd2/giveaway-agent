"""Web UI — FastAPI + Jinja, read-only over pre-computed rows (§4).

The one carved-out live-Claude path is /add (guided card ID, §3b).
"""
from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from ..brain import Brain
from ..config import Config
from ..models import (OBS_MATCHED, OBS_REJECTED, AlertRule, Card,
                      InventoryItem)
from ..sources import imports as imports_mod
from ..store import Store

WEB_DIR = Path(__file__).parent


def _fmt_usd(cents) -> str:
    if cents is None:
        return "—"
    return f"${cents / 100:,.0f}"


def create_app(cfg: Config) -> FastAPI:
    app = FastAPI(title="Card Tracker")
    templates = Jinja2Templates(directory=str(WEB_DIR / "templates"))
    templates.env.filters["usd"] = _fmt_usd
    app.mount("/static", StaticFiles(directory=str(WEB_DIR / "static")), name="static")

    def store() -> Store:
        return Store(cfg.db_path)

    def render(request: Request, name: str, **ctx):
        return templates.TemplateResponse(request, name, ctx)

    # ---------- dashboard ----------

    @app.get("/", response_class=HTMLResponse)
    def dashboard(request: Request):
        s = store()
        series = s.portfolio_series()
        runs = s.recent_runs(3)
        review_n = len(s.review_queue())

        movers = []
        for item in s.inventory():
            if item["status"] == "SOLD":
                continue
            pts = s.price_series(item["card_id"])
            if len(pts) >= 2 and pts[-1]["market_value_cents"] and pts[-2]["market_value_cents"]:
                pct = (pts[-1]["market_value_cents"] - pts[-2]["market_value_cents"]) \
                    / pts[-2]["market_value_cents"] * 100
                movers.append({"item": item, "value": pts[-1]["market_value_cents"],
                               "pct": pct})
        movers.sort(key=lambda m: abs(m["pct"]), reverse=True)

        last = series[-1] if series else None
        prev = series[-2] if len(series) >= 2 else None
        change = None
        if last and prev and prev["total_value_cents"]:
            change = {"cents": last["total_value_cents"] - prev["total_value_cents"],
                      "pct": (last["total_value_cents"] - prev["total_value_cents"])
                      / prev["total_value_cents"] * 100}
        failed_run = next((r for r in runs if r["status"] in ("FAILED", "PARTIAL")), None)
        s.close()
        return render(request, "dashboard.html", active="dashboard",
                      last=last, change=change, movers=movers[:6],
                      review_n=review_n, failed_run=failed_run,
                      chart=json.dumps([r["total_value_cents"] for r in series]))

    # ---------- comps ----------

    @app.get("/comps", response_class=HTMLResponse)
    def comps(request: Request, q: str = ""):
        s = store()
        result = None
        if q:
            like = f"%{q.strip()}%"
            row = s.db.execute(
                "SELECT * FROM cards WHERE canonical_title LIKE ? "
                "OR (player || ' ' || year || ' ' || brand_set || ' ' || card_number"
                " || ' ' || parallel || ' ' || grade) LIKE ? LIMIT 1",
                (like, like)).fetchone()
            if row:
                pp = s.latest_price(row["id"])
                sales = [r for r in s.sales_for_card(row["id"])][:15]
                watched = any(w["card_id"] == row["id"] for w in s.active_watchlist())
                in_inv = s.db.execute(
                    "SELECT COALESCE(SUM(quantity),0) n FROM inventory_items"
                    " WHERE card_id=? AND status!='SOLD'", (row["id"],)).fetchone()["n"]
                result = {"card": row, "price": pp, "sales": sales,
                          "watched": watched, "in_inventory": in_inv}
        s.close()
        return render(request, "comps.html", active="comps", q=q, result=result)

    # ---------- card detail ----------

    @app.get("/card/{card_id}", response_class=HTMLResponse)
    def card_detail(request: Request, card_id: int):
        s = store()
        card = s.get_card(card_id)
        if card is None:
            s.close()
            return RedirectResponse("/", status_code=303)
        pts = s.price_series(card_id)
        pp = pts[-1] if pts else None
        sales = s.sales_for_card(card_id)[:20]
        watched = any(w["card_id"] == card_id for w in s.active_watchlist())
        s.close()
        return render(request, "card.html", active="comps", card=card, price=pp,
                      sales=sales, watched=watched,
                      chart=json.dumps([p["market_value_cents"] or 0 for p in pts]))

    @app.post("/card/{card_id}/watch")
    def toggle_watch(card_id: int, on: str = Form("1"), query: str = Form("")):
        s = store()
        if on == "1":
            card = s.get_card(card_id)
            s.watch(card_id, query or imports_mod._search_query(card))
        else:
            s.unwatch(card_id)
        s.close()
        return RedirectResponse(f"/card/{card_id}", status_code=303)

    # ---------- inventory ----------

    @app.get("/inventory", response_class=HTMLResponse)
    def inventory(request: Request, f: str = "all"):
        s = store()
        items = []
        for item in s.inventory():
            pp = s.latest_price(item["card_id"])
            pts = s.price_series(item["card_id"])
            pct30 = None
            if len(pts) >= 2:
                base = next((p for p in pts
                             if p["market_value_cents"] and
                             (datetime.fromisoformat(pts[-1]["date"]) -
                              datetime.fromisoformat(p["date"])).days <= 30), None)
                if base and pts[-1]["market_value_cents"] and base["market_value_cents"]:
                    pct30 = (pts[-1]["market_value_cents"] - base["market_value_cents"]) \
                        / base["market_value_cents"] * 100
            items.append({"row": item, "price": pp, "pct30": pct30})
        watch_only = []
        inv_card_ids = {i["row"]["card_id"] for i in items}
        for w in s.active_watchlist():
            if w["card_id"] not in inv_card_ids:
                watch_only.append({"watch": w, "card": s.get_card(w["card_id"]),
                                   "price": s.latest_price(w["card_id"])})
        pending_n = len(s.pending_observations())
        s.close()
        if f in ("held", "listed", "sold"):
            items = [i for i in items if i["row"]["status"].lower() == f]
        return render(request, "inventory.html", active="inventory", items=items,
                      watch_only=watch_only, f=f, pending_n=pending_n)

    @app.post("/inventory/{item_id}/sold")
    def mark_sold(item_id: int, sold_date: str = Form(...), price: str = Form(...)):
        s = store()
        cents = int(round(float(price.replace("$", "").replace(",", "")) * 100))
        s.mark_sold(item_id, sold_date, cents)
        s.close()
        return RedirectResponse("/inventory", status_code=303)

    # ---------- alerts ----------

    @app.get("/alerts", response_class=HTMLResponse)
    def alerts(request: Request):
        s = store()
        rules = s.alert_rules()
        cards = s.all_cards()
        s.close()
        return render(request, "alerts.html", active="alerts", rules=rules,
                      cards=cards)

    @app.post("/alerts/add")
    def alerts_add(card_id: int = Form(...), rule_type: str = Form(...),
                   threshold: str = Form(...)):
        s = store()
        t = float(threshold.replace("$", "").replace("%", "").replace(",", ""))
        if rule_type in ("VALUE_ABOVE", "VALUE_BELOW"):
            t *= 100  # dollars -> cents
        s.add_alert(AlertRule(id=None, card_id=card_id, rule_type=rule_type,
                              threshold=t))
        s.close()
        return RedirectResponse("/alerts", status_code=303)

    @app.post("/alerts/{alert_id}/toggle")
    def alerts_toggle(alert_id: int, active: str = Form("0")):
        s = store()
        s.set_alert_active(alert_id, active == "1")
        s.close()
        return RedirectResponse("/alerts", status_code=303)

    # ---------- guided add (the live-Claude carve-out, §3b) ----------

    @app.get("/add", response_class=HTMLResponse)
    def add_form(request: Request):
        return render(request, "add.html", active="inventory", result=None,
                      description="", answers_json="[]")

    @app.post("/add/identify", response_class=HTMLResponse)
    def add_identify(request: Request, description: str = Form(...),
                     answers_json: str = Form("[]"), answer: str = Form("")):
        answers = json.loads(answers_json or "[]")
        if answer:
            answers.append(answer)
        brain = Brain(cfg)
        res = brain.identify_card(description, answers)
        result = res.data if res.ok else {"error": res.error}
        return render(request, "add.html", active="inventory", result=result,
                      description=description, answers_json=json.dumps(answers))

    @app.post("/add/confirm")
    def add_confirm(player: str = Form(...), year: str = Form(...),
                    brand_set: str = Form(...), card_number: str = Form(""),
                    parallel: str = Form("Base"), grade: str = Form("RAW"),
                    search_query: str = Form(""), quantity: int = Form(1),
                    cost: str = Form("0"), own: str = Form("1")):
        s = store()
        card_id = s.get_or_create_card(Card(
            id=None, player=player, year=year, brand_set=brand_set,
            card_number=card_number, parallel=parallel or "Base",
            grade=grade or "RAW"))
        if own == "1":
            cents = int(round(float(cost.replace("$", "").replace(",", "") or 0) * 100))
            s.add_inventory(InventoryItem(id=None, card_id=card_id,
                                          quantity=quantity,
                                          cost_basis_cents=cents, source="manual"))
        card = s.get_card(card_id)
        s.watch(card_id, search_query or imports_mod._search_query(card))
        s.close()
        return RedirectResponse(f"/card/{card_id}", status_code=303)

    # ---------- import ----------

    @app.get("/import", response_class=HTMLResponse)
    def import_form(request: Request):
        return render(request, "import.html", active="inventory", rows=None,
                      raw="", error="")

    @app.post("/import/preview", response_class=HTMLResponse)
    def import_preview(request: Request, raw: str = Form(...)):
        brain = Brain(cfg)
        rows, error = imports_mod.preview(brain, raw)
        return render(request, "import.html", active="inventory", rows=rows,
                      raw=raw, error=error,
                      rows_json=json.dumps([r.__dict__ for r in rows]))

    @app.post("/import/commit")
    def import_commit(rows_json: str = Form(...)):
        rows = [imports_mod.ImportRow(**r) for r in json.loads(rows_json)]
        confident = [r for r in rows if r.confidence >= cfg.min_confidence
                     and not r.question]
        s = store()
        imports_mod.commit(s, confident)
        s.close()
        return RedirectResponse("/inventory", status_code=303)

    # ---------- ingest / review ----------

    @app.get("/ingest", response_class=HTMLResponse)
    def ingest_view(request: Request):
        s = store()
        runs = s.recent_runs(8)
        queue = s.review_queue()
        pending_n = len(s.pending_observations())
        cards = s.all_cards()
        s.close()
        return render(request, "ingest.html", active="ingest", runs=runs,
                      queue=queue, pending_n=pending_n, cards=cards,
                      budget=cfg.nightly_llm_token_budget)

    @app.post("/ingest/run")
    def ingest_run_now():
        from ..main import nightly_job
        threading.Thread(target=nightly_job, daemon=True).start()
        return RedirectResponse("/ingest", status_code=303)

    @app.post("/review/{obs_id}")
    def review_action(obs_id: int, action: str = Form(...),
                      card_id: str = Form("")):
        s = store()
        if action == "confirm" and card_id:
            s.set_match(obs_id, int(card_id), 1.0, OBS_MATCHED, reviewed=True)
            s.promote_matched()
        else:
            s.set_match(obs_id, None, 1.0, OBS_REJECTED, reviewed=True)
        s.close()
        return RedirectResponse("/ingest", status_code=303)

    return app
