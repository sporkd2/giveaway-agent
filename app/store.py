"""SQLite persistence: dedupe seen giveaways, track pending entries, learn field answers."""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Optional

from .config import DATA_DIR

# pending_entries.status state machine (posture B — prefilled-link handoff):
#   DISCOVERED -> QUESTIONING -> READY -> SENT -> ENTERED | SKIPPED
# (QUESTIONING is skipped when there are no unknown fields.) The agent never
# submits; ENTERED/SKIPPED are tracking states the user sets from Telegram.
SCHEMA = """
CREATE TABLE IF NOT EXISTS seen_giveaways (
    id          TEXT PRIMARY KEY,
    title       TEXT,
    url         TEXT,
    source      TEXT,
    detected_at REAL
);

CREATE TABLE IF NOT EXISTS pending_entries (
    giveaway_id TEXT PRIMARY KEY,
    title       TEXT,
    url         TEXT,
    status      TEXT NOT NULL,
    fill_plan   TEXT,   -- json: {field_key: value}
    questions   TEXT,   -- json: [{field_key, label, prompt}]
    fields      TEXT,   -- json: serialized form fields (for rebuilding the link)
    screenshot  TEXT,   -- path on disk
    mode        TEXT,   -- "prefill" | "handoff"
    link        TEXT,   -- prefilled URL (prefill) or bare entry URL (handoff)
    form_method TEXT,   -- "get" | "post" | ""
    form_action TEXT,
    result      TEXT,   -- json: misc
    chat_message_id INTEGER,
    created_at  REAL,
    updated_at  REAL
);

CREATE TABLE IF NOT EXISTS field_answers (
    field_key   TEXT PRIMARY KEY,  -- normalized label/name of the form field
    value       TEXT,
    updated_at  REAL
);
"""


class Store:
    def __init__(self, db_path: Optional[Path] = None):
        self.db_path = db_path or (DATA_DIR / "agent.db")
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(SCHEMA)
        self._conn.commit()

    # --- dedupe ---------------------------------------------------------
    def is_seen(self, giveaway_id: str) -> bool:
        cur = self._conn.execute(
            "SELECT 1 FROM seen_giveaways WHERE id = ?", (giveaway_id,)
        )
        return cur.fetchone() is not None

    def mark_seen(self, giveaway_id: str, title: str, url: str, source: str) -> None:
        self._conn.execute(
            "INSERT OR IGNORE INTO seen_giveaways (id, title, url, source, detected_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (giveaway_id, title, url, source, time.time()),
        )
        self._conn.commit()

    # --- pending entries ------------------------------------------------
    def create_pending(self, giveaway_id: str, title: str, url: str) -> None:
        now = time.time()
        self._conn.execute(
            "INSERT OR REPLACE INTO pending_entries "
            "(giveaway_id, title, url, status, created_at, updated_at) "
            "VALUES (?, ?, ?, 'DISCOVERED', ?, ?)",
            (giveaway_id, title, url, now, now),
        )
        self._conn.commit()

    def update_pending(self, giveaway_id: str, **fields) -> None:
        if not fields:
            return
        for json_key in ("fill_plan", "questions", "fields", "result"):
            if json_key in fields and not isinstance(fields[json_key], (str, type(None))):
                fields[json_key] = json.dumps(fields[json_key])
        fields["updated_at"] = time.time()
        cols = ", ".join(f"{k} = ?" for k in fields)
        self._conn.execute(
            f"UPDATE pending_entries SET {cols} WHERE giveaway_id = ?",
            (*fields.values(), giveaway_id),
        )
        self._conn.commit()

    def get_pending(self, giveaway_id: str) -> Optional[dict]:
        cur = self._conn.execute(
            "SELECT * FROM pending_entries WHERE giveaway_id = ?", (giveaway_id,)
        )
        row = cur.fetchone()
        return self._row_to_pending(row) if row else None

    def find_pending_by_message(self, chat_message_id: int) -> Optional[dict]:
        cur = self._conn.execute(
            "SELECT * FROM pending_entries WHERE chat_message_id = ?", (chat_message_id,)
        )
        row = cur.fetchone()
        return self._row_to_pending(row) if row else None

    def entries_in_status(self, status: str) -> list[dict]:
        cur = self._conn.execute(
            "SELECT * FROM pending_entries WHERE status = ?", (status,)
        )
        return [self._row_to_pending(r) for r in cur.fetchall()]

    def count_seen(self) -> int:
        return self._conn.execute(
            "SELECT COUNT(*) AS c FROM seen_giveaways"
        ).fetchone()["c"]

    def status_counts(self) -> dict[str, int]:
        cur = self._conn.execute(
            "SELECT status, COUNT(*) AS c FROM pending_entries GROUP BY status"
        )
        return {r["status"]: r["c"] for r in cur.fetchall()}

    @staticmethod
    def _row_to_pending(row: sqlite3.Row) -> dict:
        d = dict(row)
        for json_key in ("fill_plan", "questions", "fields", "result"):
            if d.get(json_key):
                d[json_key] = json.loads(d[json_key])
        return d

    # --- learned field answers -----------------------------------------
    def get_field_answer(self, field_key: str) -> Optional[str]:
        cur = self._conn.execute(
            "SELECT value FROM field_answers WHERE field_key = ?", (field_key,)
        )
        row = cur.fetchone()
        return row["value"] if row else None

    def all_field_answers(self) -> dict[str, str]:
        cur = self._conn.execute("SELECT field_key, value FROM field_answers")
        return {r["field_key"]: r["value"] for r in cur.fetchall()}

    def set_field_answer(self, field_key: str, value: str) -> None:
        self._conn.execute(
            "INSERT OR REPLACE INTO field_answers (field_key, value, updated_at) "
            "VALUES (?, ?, ?)",
            (field_key, value, time.time()),
        )
        self._conn.commit()
