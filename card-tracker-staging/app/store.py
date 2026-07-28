"""SQLite store. Every write is idempotent by construction (design §5).

The three review-driven guarantees live here:
  1. raw_observations is the staging table + review queue + match cache —
     UNIQUE(source, source_item_id) makes nightly re-runs no-ops.
  2. sales/listings promote exactly once via UNIQUE(observation_id).
  3. Time-series tables have real PKs, so rollup re-runs overwrite.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

from . import models

SCHEMA = """
PRAGMA journal_mode=WAL;

CREATE TABLE IF NOT EXISTS cards (
  id INTEGER PRIMARY KEY,
  player TEXT NOT NULL, year TEXT NOT NULL, brand_set TEXT NOT NULL,
  card_number TEXT NOT NULL, parallel TEXT NOT NULL DEFAULT 'Base',
  variation TEXT NOT NULL DEFAULT '',
  grade TEXT NOT NULL DEFAULT 'RAW',
  sport TEXT NOT NULL DEFAULT '', rookie_flag INTEGER NOT NULL DEFAULT 0,
  image_url TEXT NOT NULL DEFAULT '', canonical_title TEXT NOT NULL DEFAULT '',
  UNIQUE(player, year, brand_set, card_number, parallel, grade)
);

CREATE TABLE IF NOT EXISTS raw_observations (
  id INTEGER PRIMARY KEY,
  source TEXT NOT NULL, source_item_id TEXT NOT NULL,
  kind TEXT NOT NULL CHECK (kind IN ('SOLD','ACTIVE')),
  raw_title TEXT NOT NULL, price_cents INTEGER NOT NULL,
  currency TEXT NOT NULL DEFAULT 'USD',
  bo_flag INTEGER NOT NULL DEFAULT 0,
  bo_price_unreliable INTEGER NOT NULL DEFAULT 0,
  observed_date TEXT NOT NULL DEFAULT '',
  listing_url TEXT NOT NULL DEFAULT '',
  screenshot_path TEXT NOT NULL DEFAULT '',
  card_id INTEGER REFERENCES cards(id),
  match_confidence REAL,
  status TEXT NOT NULL DEFAULT 'PENDING'
    CHECK (status IN ('PENDING','MATCHED','NEEDS_REVIEW','REJECTED')),
  reviewed_by_user INTEGER NOT NULL DEFAULT 0,
  UNIQUE(source, source_item_id)
);
CREATE INDEX IF NOT EXISTS idx_obs_status ON raw_observations(status);
CREATE INDEX IF NOT EXISTS idx_obs_title ON raw_observations(raw_title);

CREATE TABLE IF NOT EXISTS sales (
  id INTEGER PRIMARY KEY,
  observation_id INTEGER NOT NULL UNIQUE REFERENCES raw_observations(id),
  card_id INTEGER NOT NULL REFERENCES cards(id),
  source TEXT NOT NULL, price_cents INTEGER NOT NULL,
  currency TEXT NOT NULL DEFAULT 'USD',
  best_offer_flag INTEGER NOT NULL DEFAULT 0,
  bo_price_unreliable INTEGER NOT NULL DEFAULT 0,
  sold_date TEXT NOT NULL, listing_url TEXT NOT NULL DEFAULT '',
  is_outlier INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_sales_card_date ON sales(card_id, sold_date);

CREATE TABLE IF NOT EXISTS listings (
  id INTEGER PRIMARY KEY,
  observation_id INTEGER NOT NULL UNIQUE REFERENCES raw_observations(id),
  card_id INTEGER NOT NULL REFERENCES cards(id),
  source TEXT NOT NULL, ask_price_cents INTEGER NOT NULL,
  currency TEXT NOT NULL DEFAULT 'USD',
  seen_date TEXT NOT NULL, listing_url TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS inventory_items (
  id INTEGER PRIMARY KEY,
  card_id INTEGER NOT NULL REFERENCES cards(id),
  quantity INTEGER NOT NULL DEFAULT 1,
  acquired_date TEXT NOT NULL DEFAULT '',
  cost_basis_cents INTEGER NOT NULL DEFAULT 0,
  source TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'HELD' CHECK (status IN ('HELD','LISTED','SOLD')),
  sold_date TEXT NOT NULL DEFAULT '', sold_price_cents INTEGER NOT NULL DEFAULT 0,
  notes TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS price_history (
  card_id INTEGER NOT NULL REFERENCES cards(id),
  date TEXT NOT NULL,
  market_value_cents INTEGER,
  low_cents INTEGER, high_cents INTEGER,
  comp_count INTEGER NOT NULL DEFAULT 0,
  stale_days INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (card_id, date)
);

CREATE TABLE IF NOT EXISTS portfolio_history (
  date TEXT PRIMARY KEY,
  total_value_cents INTEGER NOT NULL,
  cost_basis_cents INTEGER NOT NULL,
  unrealized_pl_cents INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS set_knowledge (
  id INTEGER PRIMARY KEY,
  year TEXT NOT NULL, brand_set TEXT NOT NULL, sport TEXT NOT NULL DEFAULT '',
  parallels_json TEXT NOT NULL DEFAULT '[]',
  last_verified TEXT NOT NULL DEFAULT '',
  UNIQUE(year, brand_set)
);

CREATE TABLE IF NOT EXISTS watchlist (
  id INTEGER PRIMARY KEY,
  card_id INTEGER NOT NULL UNIQUE REFERENCES cards(id),
  active INTEGER NOT NULL DEFAULT 1,
  search_query TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS alerts (
  id INTEGER PRIMARY KEY,
  card_id INTEGER NOT NULL REFERENCES cards(id),
  rule_type TEXT NOT NULL CHECK (rule_type IN ('MOVE_PCT','VALUE_ABOVE','VALUE_BELOW')),
  threshold REAL NOT NULL,
  active INTEGER NOT NULL DEFAULT 1,
  last_fired TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS ingest_runs (
  id INTEGER PRIMARY KEY,
  started_at TEXT NOT NULL, finished_at TEXT NOT NULL DEFAULT '',
  cards_processed INTEGER NOT NULL DEFAULT 0,
  comps_added INTEGER NOT NULL DEFAULT 0,
  llm_calls INTEGER NOT NULL DEFAULT 0, llm_tokens INTEGER NOT NULL DEFAULT 0,
  errors TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'RUNNING'
);
"""


class Store:
    def __init__(self, db_path: str | Path):
        db_path = Path(db_path)
        if str(db_path) != ":memory:":
            db_path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(db_path))
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        self.db.commit()

    def close(self) -> None:
        self.db.close()

    # ---------- cards ----------

    def get_or_create_card(self, c: models.Card) -> int:
        """Get-or-create against the natural key (§5: matcher never mints dupes)."""
        row = self.db.execute(
            "SELECT id FROM cards WHERE player=? AND year=? AND brand_set=? "
            "AND card_number=? AND parallel=? AND grade=?",
            c.natural_key(),
        ).fetchone()
        if row:
            return row["id"]
        title = c.canonical_title or c.derive_title()
        cur = self.db.execute(
            "INSERT INTO cards (player, year, brand_set, card_number, parallel, variation,"
            " grade, sport, rookie_flag, image_url, canonical_title)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (c.player, c.year, c.brand_set, c.card_number, c.parallel, c.variation,
             c.grade, c.sport, int(c.rookie_flag), c.image_url, title),
        )
        self.db.commit()
        return cur.lastrowid

    def get_card(self, card_id: int) -> sqlite3.Row | None:
        return self.db.execute("SELECT * FROM cards WHERE id=?", (card_id,)).fetchone()

    def all_cards(self) -> list[sqlite3.Row]:
        return self.db.execute("SELECT * FROM cards ORDER BY player, year").fetchall()

    # ---------- raw observations (staging) ----------

    def add_observation(self, o: models.RawObservation) -> bool:
        """INSERT OR IGNORE; returns True if the row was new."""
        cur = self.db.execute(
            "INSERT OR IGNORE INTO raw_observations"
            " (source, source_item_id, kind, raw_title, price_cents, currency, bo_flag,"
            "  bo_price_unreliable, observed_date, listing_url, screenshot_path,"
            "  card_id, match_confidence, status, reviewed_by_user)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (o.source, o.source_item_id, o.kind, o.raw_title, o.price_cents, o.currency,
             int(o.bo_flag), int(o.bo_price_unreliable), o.observed_date, o.listing_url,
             o.screenshot_path, o.card_id, o.match_confidence, o.status,
             int(o.reviewed_by_user)),
        )
        self.db.commit()
        return cur.rowcount > 0

    def pending_observations(self, limit: int = 1000) -> list[sqlite3.Row]:
        return self.db.execute(
            "SELECT * FROM raw_observations WHERE status='PENDING' ORDER BY id LIMIT ?",
            (limit,),
        ).fetchall()

    def review_queue(self) -> list[sqlite3.Row]:
        return self.db.execute(
            "SELECT o.*, c.canonical_title FROM raw_observations o"
            " LEFT JOIN cards c ON c.id = o.card_id"
            " WHERE o.status='NEEDS_REVIEW' ORDER BY o.id"
        ).fetchall()

    def cached_match(self, raw_title: str) -> sqlite3.Row | None:
        """Match cache: an identical title already matched (or user-confirmed) → reuse."""
        return self.db.execute(
            "SELECT card_id, match_confidence FROM raw_observations"
            " WHERE raw_title=? AND status='MATCHED' AND card_id IS NOT NULL"
            " ORDER BY reviewed_by_user DESC, id DESC LIMIT 1",
            (raw_title,),
        ).fetchone()

    def set_match(self, obs_id: int, card_id: int | None, confidence: float,
                  status: str, reviewed: bool = False) -> None:
        self.db.execute(
            "UPDATE raw_observations SET card_id=?, match_confidence=?, status=?,"
            " reviewed_by_user=? WHERE id=?",
            (card_id, confidence, status, int(reviewed), obs_id),
        )
        self.db.commit()

    # ---------- promotion ----------

    def promote_matched(self) -> int:
        """MATCHED observations → sales/listings, exactly once each. Returns # promoted."""
        rows = self.db.execute(
            "SELECT o.* FROM raw_observations o"
            " WHERE o.status='MATCHED' AND o.card_id IS NOT NULL"
            "   AND o.id NOT IN (SELECT observation_id FROM sales)"
            "   AND o.id NOT IN (SELECT observation_id FROM listings)"
        ).fetchall()
        n = 0
        for o in rows:
            if o["kind"] == "SOLD":
                self.db.execute(
                    "INSERT OR IGNORE INTO sales (observation_id, card_id, source,"
                    " price_cents, currency, best_offer_flag, bo_price_unreliable,"
                    " sold_date, listing_url)"
                    " VALUES (?,?,?,?,?,?,?,?,?)",
                    (o["id"], o["card_id"], o["source"], o["price_cents"], o["currency"],
                     o["bo_flag"], o["bo_price_unreliable"], o["observed_date"],
                     o["listing_url"]),
                )
            else:
                self.db.execute(
                    "INSERT OR IGNORE INTO listings (observation_id, card_id, source,"
                    " ask_price_cents, currency, seen_date, listing_url)"
                    " VALUES (?,?,?,?,?,?,?)",
                    (o["id"], o["card_id"], o["source"], o["price_cents"], o["currency"],
                     o["observed_date"], o["listing_url"]),
                )
            n += 1
        self.db.commit()
        return n

    def sales_for_card(self, card_id: int, since: str | None = None) -> list[sqlite3.Row]:
        q = ("SELECT s.*, o.raw_title FROM sales s"
             " JOIN raw_observations o ON o.id = s.observation_id"
             " WHERE s.card_id=?"
             + (" AND s.sold_date >= ?" if since else "")
             + " ORDER BY s.sold_date DESC")
        args = (card_id, since) if since else (card_id,)
        return self.db.execute(q, args).fetchall()

    def mark_outlier(self, sale_id: int, is_outlier: bool = True) -> None:
        self.db.execute("UPDATE sales SET is_outlier=? WHERE id=?",
                        (int(is_outlier), sale_id))
        self.db.commit()

    # ---------- inventory / watchlist ----------

    def add_inventory(self, item: models.InventoryItem) -> int:
        cur = self.db.execute(
            "INSERT INTO inventory_items (card_id, quantity, acquired_date,"
            " cost_basis_cents, source, status, sold_date, sold_price_cents, notes)"
            " VALUES (?,?,?,?,?,?,?,?,?)",
            (item.card_id, item.quantity, item.acquired_date, item.cost_basis_cents,
             item.source, item.status, item.sold_date, item.sold_price_cents, item.notes),
        )
        self.db.commit()
        return cur.lastrowid

    def inventory(self) -> list[sqlite3.Row]:
        return self.db.execute(
            "SELECT i.*, c.canonical_title, c.player, c.year, c.brand_set,"
            " c.card_number, c.parallel, c.grade"
            " FROM inventory_items i JOIN cards c ON c.id=i.card_id ORDER BY c.player"
        ).fetchall()

    def mark_sold(self, item_id: int, sold_date: str, sold_price_cents: int) -> None:
        self.db.execute(
            "UPDATE inventory_items SET status='SOLD', sold_date=?, sold_price_cents=?"
            " WHERE id=?", (sold_date, sold_price_cents, item_id))
        self.db.commit()

    def watch(self, card_id: int, search_query: str) -> None:
        self.db.execute(
            "INSERT INTO watchlist (card_id, active, search_query) VALUES (?,1,?)"
            " ON CONFLICT(card_id) DO UPDATE SET active=1, search_query=excluded.search_query",
            (card_id, search_query),
        )
        self.db.commit()

    def unwatch(self, card_id: int) -> None:
        self.db.execute("UPDATE watchlist SET active=0 WHERE card_id=?", (card_id,))
        self.db.commit()

    def active_watchlist(self) -> list[sqlite3.Row]:
        return self.db.execute(
            "SELECT w.*, c.canonical_title FROM watchlist w JOIN cards c ON c.id=w.card_id"
            " WHERE w.active=1"
        ).fetchall()

    # ---------- rollups ----------

    def upsert_price_point(self, p: models.PricePoint) -> None:
        self.db.execute(
            "INSERT INTO price_history (card_id, date, market_value_cents, low_cents,"
            " high_cents, comp_count, stale_days) VALUES (?,?,?,?,?,?,?)"
            " ON CONFLICT(card_id, date) DO UPDATE SET"
            " market_value_cents=excluded.market_value_cents, low_cents=excluded.low_cents,"
            " high_cents=excluded.high_cents, comp_count=excluded.comp_count,"
            " stale_days=excluded.stale_days",
            (p.card_id, p.date, p.market_value_cents, p.low_cents, p.high_cents,
             p.comp_count, p.stale_days),
        )
        self.db.commit()

    def latest_price(self, card_id: int, before: str | None = None) -> sqlite3.Row | None:
        q = ("SELECT * FROM price_history WHERE card_id=?"
             + (" AND date < ?" if before else "") + " ORDER BY date DESC LIMIT 1")
        args = (card_id, before) if before else (card_id,)
        return self.db.execute(q, args).fetchone()

    def price_series(self, card_id: int) -> list[sqlite3.Row]:
        return self.db.execute(
            "SELECT * FROM price_history WHERE card_id=? ORDER BY date", (card_id,)
        ).fetchall()

    def upsert_portfolio_point(self, date: str, total: int, basis: int) -> None:
        self.db.execute(
            "INSERT INTO portfolio_history (date, total_value_cents, cost_basis_cents,"
            " unrealized_pl_cents) VALUES (?,?,?,?)"
            " ON CONFLICT(date) DO UPDATE SET total_value_cents=excluded.total_value_cents,"
            " cost_basis_cents=excluded.cost_basis_cents,"
            " unrealized_pl_cents=excluded.unrealized_pl_cents",
            (date, total, basis, total - basis),
        )
        self.db.commit()

    def portfolio_series(self) -> list[sqlite3.Row]:
        return self.db.execute("SELECT * FROM portfolio_history ORDER BY date").fetchall()

    # ---------- alerts / runs ----------

    def alert_rules(self, active_only: bool = False) -> list[sqlite3.Row]:
        q = ("SELECT a.*, c.canonical_title FROM alerts a JOIN cards c ON c.id=a.card_id"
             + (" WHERE a.active=1" if active_only else "") + " ORDER BY a.id")
        return self.db.execute(q).fetchall()

    def add_alert(self, rule: models.AlertRule) -> int:
        cur = self.db.execute(
            "INSERT INTO alerts (card_id, rule_type, threshold, active) VALUES (?,?,?,?)",
            (rule.card_id, rule.rule_type, rule.threshold, int(rule.active)))
        self.db.commit()
        return cur.lastrowid

    def set_alert_active(self, alert_id: int, active: bool) -> None:
        self.db.execute("UPDATE alerts SET active=? WHERE id=?", (int(active), alert_id))
        self.db.commit()

    def touch_alert(self, alert_id: int, fired_at: str) -> None:
        self.db.execute("UPDATE alerts SET last_fired=? WHERE id=?", (fired_at, alert_id))
        self.db.commit()

    def start_run(self, started_at: str) -> int:
        cur = self.db.execute("INSERT INTO ingest_runs (started_at) VALUES (?)",
                              (started_at,))
        self.db.commit()
        return cur.lastrowid

    def finish_run(self, run_id: int, **fields) -> None:
        cols = ", ".join(f"{k}=?" for k in fields)
        self.db.execute(f"UPDATE ingest_runs SET {cols} WHERE id=?",
                        (*fields.values(), run_id))
        self.db.commit()

    def recent_runs(self, n: int = 10) -> list[sqlite3.Row]:
        return self.db.execute(
            "SELECT * FROM ingest_runs ORDER BY id DESC LIMIT ?", (n,)).fetchall()
