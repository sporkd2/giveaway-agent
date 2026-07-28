"""Boot: web UI always on; nightly ingest scheduled inside the quiet window."""
from __future__ import annotations

import logging
import os

import uvicorn
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from .brain import Brain
from .config import load
from .notifier import make_notifier
from .pipeline.ingest import run_night
from .sources.ebay_browse import EbayBrowseSource
from .sources.ebay_sold import EbaySoldSource
from .store import Store
from .web.server import create_app

logging.basicConfig(
    level=os.environ.get("LOG_LEVEL", "INFO"),
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
log = logging.getLogger("card-tracker")


def nightly_job() -> None:
    cfg = load()
    store = Store(cfg.db_path)
    brain = Brain(cfg)
    sources = [EbayBrowseSource(cfg), EbaySoldSource(cfg)]
    notify = make_notifier(cfg)
    try:
        summary = run_night(store, brain, cfg, sources, notify=notify)
        log.info("nightly run done: %s", summary["status"])
    finally:
        store.close()


def main() -> None:
    cfg = load()
    scheduler = BackgroundScheduler(timezone=os.environ.get("TZ", "UTC"))
    scheduler.add_job(nightly_job,
                      CronTrigger(hour=cfg.quiet_start_hour, minute=0),
                      id="nightly", misfire_grace_time=3600)
    scheduler.start()
    log.info("scheduled nightly ingest at %02d:00 local", cfg.quiet_start_hour)

    app = create_app(cfg)
    uvicorn.run(app, host="0.0.0.0", port=cfg.web_port, log_level="info")


if __name__ == "__main__":
    main()
