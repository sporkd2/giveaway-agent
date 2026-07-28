# Card Tracker

Your own local **130point + Card Ladder**: a self-hosted app that keeps your sports-card
inventory, tracks each card's market value over time from real eBay sold comps, and does all of
its data ingestion overnight — on your Claude subscription, while you sleep.

Runs as a single Docker container on a Synology NAS (or any Docker host). One user, one machine,
your data.

## What it does

- **Inventory** — a catalog of the cards you hold, with cost basis, status (held / listed /
  sold), and a watchlist for cards you don't own yet.
- **Price tracking** — nightly market value per card (trimmed median of recent sold comps,
  Best-Offer prices flagged) and portfolio value over time, charted.
- **Overnight ingestion** — eBay active listings via the Browse API + sold comps via a
  Playwright scraper, matched to your catalog by Claude (headless Claude Code on your Pro/Max
  subscription), inside a quiet-hours window so it never competes with your daytime use.
- **Guided card identification** — add a card from a photo, a pasted eBay title, or a vague
  description; the app asks visual questions and pins down the exact parallel for you.
- **Alerts & digest** — % move and price-threshold rules, delivered as one Telegram message
  after the nightly run.

## Quickstart (Synology / any Docker host)

```bash
cp .env.example .env        # fill in: claude setup-token output, eBay API keys, TZ
docker compose up -d --build
# web UI: http://<nas-ip>:8130
```

**Before trusting the nightly scrape, run the M0 spike** (one evening + 5 unattended
nights — see design doc §2c):

```bash
docker compose exec card-tracker python -m scripts.m0_spike            # nightly
docker compose exec card-tracker python -m scripts.m0_spike --verdict  # after 5 nights
```

Development without Docker:

```bash
pip install -r requirements.txt && playwright install chromium
BRAIN_MODE=mock python -m app.main    # UI without Claude/eBay credentials
python -m pytest tests/               # 37 tests: idempotency, §5b formula, pipeline, web
```

## Status

**v1 code complete, pre-M0.** The pipeline, brain, UI, and deploy are built and
tested (fixtures + mock brain); the M0 scrape spike on the NAS is the gate before
nightly runs are trusted. Start here:

- **[docs/CARD_TRACKER_DESIGN.md](docs/CARD_TRACKER_DESIGN.md)** — the full design: data
  sources and their honest constraints, architecture, schema, the pinned market-value formula,
  risks, and the M0–M4 build plan.
- **[docs/mockups.html](docs/mockups.html)** — eight UI mockups (open in a browser; light and
  dark themes).

Next milestone is **M0**: a five-night scrape spike on the NAS to verify Best-Offer price
capture before any pipeline code is written (design doc §2c / §9).

## Heritage

Extracted from the [giveaway-agent](https://github.com/sporkd2/giveaway-agent) project, whose
stack (Python + SQLite + APScheduler + Playwright + Claude brain, single Docker container) this
app deliberately mirrors.
