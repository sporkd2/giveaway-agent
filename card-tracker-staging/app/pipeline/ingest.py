"""The nightly run (§6): gather → match → promote → rollup → alert → log.

Resumable by construction: every stage reads its work from the database
state the previous stage left behind, so a crash or budget stop resumes
next night with no loss and no duplication.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from ..brain import Brain
from ..config import Config
from ..models import OBS_MATCHED, OBS_NEEDS_REVIEW, OBS_REJECTED
from ..sources.base import SourceAdapter, SourceError
from ..store import Store
from . import alerts as alerts_mod
from .rollup import rollup_all

log = logging.getLogger(__name__)


def gather(store: Store, sources: list[SourceAdapter]) -> tuple[int, list[str]]:
    """Stage 2: fetch per watchlist query into raw_observations. Sequential,
    cache-aware (INSERT OR IGNORE). Returns (new_rows, errors)."""
    new = 0
    errors: list[str] = []
    for entry in store.active_watchlist():
        query = entry["search_query"] or entry["canonical_title"]
        for src in sources:
            try:
                for o in src.fetch(query):
                    if store.add_observation(o):
                        new += 1
            except SourceError as exc:
                msg = f"{src.__class__.__name__}: {exc}"
                log.warning("gather failure — %s", msg)
                errors.append(msg)
    return new, errors


def match(store: Store, brain: Brain, cfg: Config) -> dict:
    """Stage 3: batch PENDING titles through Claude within the token budget.

    Cache first: identical titles reuse earlier (esp. user-confirmed) matches.
    """
    stats = {"cache_hits": 0, "matched": 0, "needs_review": 0,
             "rejected": 0, "deferred": 0}
    pending = store.pending_observations()

    # cache pass
    uncached = []
    for o in pending:
        hit = store.cached_match(o["raw_title"])
        if hit is not None:
            store.set_match(o["id"], hit["card_id"], hit["match_confidence"],
                            OBS_MATCHED)
            stats["cache_hits"] += 1
        else:
            uncached.append(o)

    catalog = [{"id": c["id"], "canonical_title": c["canonical_title"]}
               for c in store.all_cards()]
    if not catalog:
        stats["deferred"] = len(uncached)
        return stats

    batch_size = max(1, cfg.titles_per_prompt)
    for i in range(0, len(uncached), batch_size):
        if brain.tokens >= cfg.nightly_llm_token_budget:
            stats["deferred"] += len(uncached) - i     # wait for tomorrow (§3)
            log.warning("token budget reached (%d) — deferring %d titles",
                        brain.tokens, stats["deferred"])
            break
        chunk = uncached[i:i + batch_size]
        titles = [{"id": o["id"], "title": o["raw_title"]} for o in chunk]
        res = brain.match_titles(titles, catalog)
        if not res.ok or not isinstance(res.data, list):
            log.warning("match batch failed: %s", res.error)
            stats["deferred"] += len(chunk)
            continue
        by_id = {int(m["id"]): m for m in res.data if isinstance(m, dict) and "id" in m}
        for o in chunk:
            m = by_id.get(o["id"])
            if m is None:
                stats["deferred"] += 1
                continue
            card_id = m.get("card_id")
            conf = float(m.get("confidence") or 0.0)
            if m.get("outlier_reason") and card_id is None:
                store.set_match(o["id"], None, conf, OBS_REJECTED)
                stats["rejected"] += 1
            elif card_id is not None and conf >= cfg.min_confidence:
                store.set_match(o["id"], int(card_id), conf, OBS_MATCHED)
                stats["matched"] += 1
            elif card_id is not None:
                store.set_match(o["id"], int(card_id), conf, OBS_NEEDS_REVIEW)
                stats["needs_review"] += 1
            else:
                store.set_match(o["id"], None, conf, OBS_REJECTED)
                stats["rejected"] += 1
    return stats


def run_night(store: Store, brain: Brain, cfg: Config,
              sources: list[SourceAdapter], notify=None,
              on_date: str | None = None) -> dict:
    """One full nightly run. `notify` is an optional callable(text)."""
    started = datetime.now(timezone.utc).isoformat(timespec="seconds")
    today = on_date or datetime.now(timezone.utc).date().isoformat()
    run_id = store.start_run(started)
    errors: list[str] = []
    try:
        new_rows, gather_errors = gather(store, sources)
        errors.extend(gather_errors)

        match_stats = match(store, brain, cfg)
        promoted = store.promote_matched()
        roll = rollup_all(store, cfg, today)
        fired = alerts_mod.evaluate(store, today)

        status = "OK" if not errors else ("PARTIAL" if promoted or new_rows else "FAILED")
        store.finish_run(
            run_id,
            finished_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
            cards_processed=roll["cards"], comps_added=promoted,
            llm_calls=brain.calls, llm_tokens=brain.tokens,
            errors="; ".join(errors)[:1000], status=status,
        )
        summary = {
            "date": today, "status": status, "new_observations": new_rows,
            "comps_promoted": promoted, "match": match_stats,
            "alerts_fired": [f["text"] for f in fired],
            "portfolio_total_cents": roll["total_value_cents"],
            "errors": errors,
        }
        if notify is not None:
            notify(_digest_text(summary))
        return summary
    except Exception as exc:
        store.finish_run(
            run_id,
            finished_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
            errors=str(exc)[:1000], status="FAILED")
        if notify is not None:
            notify(f"❌ Card Tracker nightly run FAILED: {exc}")
        raise


def _digest_text(s: dict) -> str:
    lines = [f"🌙 Card Tracker — {s['date']} ({s['status']})"]
    lines.append(f"Portfolio: ${s['portfolio_total_cents'] / 100:,.0f}"
                 f" · {s['comps_promoted']} new comps")
    m = s["match"]
    if m.get("needs_review"):
        lines.append(f"🔍 {m['needs_review']} matches need your review")
    if m.get("deferred"):
        lines.append(f"⏸ {m['deferred']} titles deferred (budget) — tomorrow")
    for a in s["alerts_fired"]:
        lines.append(f"🔔 {a}")
    for e in s["errors"]:
        lines.append(f"⚠️ {e}")
    return "\n".join(lines)
