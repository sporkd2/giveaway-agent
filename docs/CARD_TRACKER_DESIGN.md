# Card Tracker — Design Doc (Rough Draft)

> Your own local **130point + Card Ladder**: build an inventory, track prices over time, and
> ingest market data overnight (during "quiet hours" when you're not using your Claude sub).
> Single-machine, self-hosted, personal use. **Rough draft — meant to be argued with.**

Status: DRAFT for discussion · Owner: you · Date: 2026-07-28

---

## 1. What we're building (and why)

Two existing tools frame the target:

| Tool | What it does | What we borrow |
|------|--------------|----------------|
| **130point** | Free lookup of eBay **sold** comps — crucially the **Best Offer accepted** price eBay hides. Aggregates eBay, PWCC, Goldin, Heritage, MySlabs, Pristine. | The *comp-lookup* experience: paste a card, get real recent sale prices. |
| **Card Ladder** | Paid portfolio tracker: add your cards, see total value in real time, all-time sales history, per-player performance, price alerts, population growth, and a market-wide **Index**. | The *portfolio + time-series + alerts + personal index* experience. |

**Our version** collapses both into one local app that you own:

1. **Inventory** — a catalog of the cards you hold, with cost basis and status.
2. **Price tracking over time** — daily market value per card + total portfolio value, charted.
3. **Overnight ingestion** — the scraping + Claude-powered matching runs during a nightly quiet
   window, so it reuses your Claude/Anthropic budget when you're asleep and not competing with
   interactive use.

### Non-goals (for v1)
- Not a marketplace; we never buy/sell/list on your behalf.
- Not multi-tenant or a SaaS — one user, one machine.
- Not trying to out-cover Card Ladder's 14 platforms on day one. Start with eBay, add sources later.
- Not real-time. Prices refresh once per night. That's a feature (cost + rate-limit friendly), not a bug.

---

## 2. Data sources — the honest constraints

This is the crux, so it's up front.

| Source | Access | Gives us | Cost/limit |
|--------|--------|----------|-----------|
| **eBay Browse API** | Free dev account, app token (client-credentials, 2h expiry) | **Active** listings / asking prices | 5,000 calls/day free tier |
| **eBay sold comps** | ⚠️ **Marketplace Insights API is gated** to approved partners — not available to indie devs | Sold prices incl. Best Offer accepted | Must scrape sold pages (Playwright) or use a paid RapidAPI wrapper |
| **CSV / manual import** | You export from eBay orders, Card Ladder, a spreadsheet | Your own purchases/sales, cost basis | Free, 100% reliable |
| **Other marketplaces** (PWCC, Goldin, Heritage, MySlabs) | Scrape or public pages | More sold comps | Later phase |
| **Population (PSA/SGC/BGS)** | Scrape cert lookup or manual | Pop counts / cert verification | Later phase |

**Key decisions this forces:**
- **Sold data is scraped, not API'd.** eBay closed the free sold-price API (Finding API deprecated;
  Marketplace Insights partner-gated). Personal-scale, nightly, personal-use scraping is the
  realistic path — same posture and Playwright stack the giveaway-agent already uses. Keep volume low
  and respect robots/ToS; this is a gray area we mitigate by (a) tiny personal volume, (b) nightly
  cadence, (c) caching aggressively, (d) never reselling the data.
- **Manual/CSV import is the backbone, not a fallback.** It's the only 100%-reliable, ToS-clean
  source of *your* cost basis and true sales. Design the schema so a card can live entirely on
  imported data with zero scraping.
- **Active (Browse API) + scraped sold** together give a market value estimate. Where we have neither,
  a card just shows "no recent comps" rather than a fake number.

**Open question ①:** Are you OK relying on Playwright scraping for sold comps, or would you rather pay
for a RapidAPI sold-listings wrapper (cleaner, ~$10–30/mo, no scraping)? This is the biggest fork.

---

## 3. Where Claude fits — and the "overnight when not using my sub" idea

Claude is the **brain for messy text**, exactly like `app/brain.py` in the giveaway-agent. It is *not*
in the interactive hot path. Its jobs, all batched overnight:

1. **Listing → canonical card matching.** Raw eBay titles are chaos
   (`2018 Panini Prizm Luka Doncic RC #280 PSA 10 GEM MINT 🔥🔥`). Claude maps each to a canonical
   catalog entry (player, year, set, card #, parallel, grade) and flags low-confidence matches for
   your review instead of silently guessing.
2. **Comp de-duplication & outlier flagging.** Same sale relisted, lots vs singles, reprints, "custom"
   cards — Claude filters junk before it pollutes the price series.
3. **Normalization of imports.** A messy CSV or pasted order history becomes clean inventory rows.
4. **(Optional) morning digest.** A short natural-language summary of overnight movers.

**Why overnight:** matching a night's worth of listings is a batch of many small LLM calls. Running it
in a **quiet-hours window (e.g. 01:00–06:00 local)** means it consumes your Claude budget when you're
not using it interactively, and it never blocks the UI — the UI only ever reads pre-computed rows.

> Note on "Claude sub": the **Claude.ai subscription** (Pro/Max) and the **Anthropic API** (pay-per-token,
> what `app/brain.py` uses) are billed separately — a subscription doesn't grant API credits. This app,
> like giveaway-agent, needs an **`ANTHROPIC_API_KEY`**. "When not using my sub" still holds as intent
> (run it while you're idle), but let's confirm which budget we're spending. **Open question ②.**

**Cost control knobs:** cheap model (Haiku) for matching, expensive only for ambiguous cases;
hard nightly cap on number of LLM calls; cache every match so a title is never re-matched.

### 3b. Card identification assistant (interactive — the one daytime Claude use)

You shouldn't need to be a parallels expert to use this app. Modern sets are a minefield —
a single card number can exist as Base, Silver, Red /299, Blue /199, Gold /10, Black 1/1, plus
retail-exclusive variants — and getting the parallel wrong means tracking the wrong market
entirely (a Base and a Gold /10 differ by 100x).

So **adding a card is a guided conversation, not a form**:

1. **Start from whatever you have** — a photo of the card, a pasted eBay title, or just
   "2018 Prizm Luka rookie."
2. **Claude narrows it down** using set-checklist knowledge: it asks *visual* questions a
   non-expert can answer ("Is the background shiny/rainbow or plain?", "Is there a number like
   /299 stamped on the front or back?", "What color is the border?") — never jargon-first.
3. **Disambiguation screen** shows the remaining candidates side by side with plain-English
   descriptions and their rough market values, so a wrong pick is visibly wrong
   ("Base ≈ $1,240 vs Silver ≈ $4,900 — if you paid $60, it's probably Base").
4. **Canonical naming is generated, not typed.** Once identified, the app writes the canonical
   title (`2018 Panini Prizm #280 Luka Dončić RC — Silver Prizm — PSA 10`) and the search
   queries used for nightly ingest. You never hand-author either.

This is the one place Claude runs interactively (small, single calls) rather than overnight.
The same identification logic doubles as the overnight matcher's brain — one skill, two entry
points. A local `set_knowledge` table caches per-set parallel checklists (seeded by Claude,
corrected by you) so repeat adds from the same set get cheaper and don't re-ask.

---

## 4. Architecture

Mirrors the giveaway-agent stack so it runs the same way (single Docker container on your NAS/PC, or
plain `python -m`), with a small web UI added.

```
                         ┌────────────────────────────────────────────┐
                         │   Nightly scheduler (APScheduler, cron)     │
                         │   quiet window 01:00–06:00                  │
                         └───────────────┬────────────────────────────┘
                                         │ for each watched card
        ┌────────────────────────────────┼────────────────────────────────┐
        ▼                                ▼                                 ▼
  eBay Browse API              Sold-comp scraper                   CSV / manual
  (active asks)                (Playwright, eBay sold)             import (your data)
        └────────────────┬───────────────┴─────────────────┬───────────────┘
                         ▼                                  ▼
                 raw listings/sales  ─────────►  Claude brain (match/dedupe/normalize)
                                                          │
                                                          ▼
                                        SQLite  (canonical + observations + rollups)
                                                          │
                        ┌─────────────────────────────────┼──────────────────────┐
                        ▼                                  ▼                       ▼
               nightly rollup job                 alert evaluation          morning digest
           (market value, portfolio,             (rules → notify)          (Telegram, optional)
            personal index)                                                
                                                          │
                                                          ▼
                                        Local web UI (FastAPI + HTML/Alpine or small React)
                                        read-only over pre-computed rows
```

### Components (proposed layout, mirroring existing `app/`)
```
app/
  main.py            # boot, scheduler wiring (exists in giveaway-agent — same pattern)
  scheduler.py       # quiet-hours cron window
  config.py          # env + yaml (exists)
  store.py           # SQLite access (exists — extend schema)
  models.py          # dataclasses (exists — extend)
  brain.py           # Claude: match / dedupe / normalize (exists — repurpose)
  sources/
    ebay_browse.py   # active listings via Browse API
    ebay_sold.py     # sold comps via Playwright scrape
    imports.py       # CSV / paste import
  pipeline/
    ingest.py        # orchestrate a night's run
    rollup.py        # daily market value + portfolio + index
    alerts.py        # rule evaluation
  web/
    server.py        # FastAPI, serves UI + JSON
    static/          # the mockups become this
  notifier.py        # Telegram digest (exists — reuse)
data/
  cards.db           # SQLite
  screenshots/       # scrape evidence per comp (optional)
```

### Tech choices
- **Python + SQLite + APScheduler + Playwright + Anthropic SDK** — identical to giveaway-agent, so
  one Docker image, one deploy story, minimal new deps.
- **Web UI: FastAPI + server-rendered HTML + Alpine.js + a small chart lib** (uPlot/Chart.js).
  Keeps it a single container with no separate frontend build. (Alternative: a Vite/React SPA if you
  want it fancier — heavier. **Open question ③.**)
- **Charts:** daily granularity, so lightweight client-side charting is plenty.

---

## 5. Data model (first cut)

```sql
-- Canonical catalog: one row per distinct card (grade-specific)
cards(
  id, player, year, brand_set, card_number, parallel, variation,
  grade,            -- 'RAW', 'PSA 10', 'BGS 9.5', ...
  sport, rookie_flag, image_url, canonical_title
)

-- What YOU own (can reference a card even with zero market data)
inventory_items(
  id, card_id, quantity,
  acquired_date, cost_basis_cents, source,   -- how/where you got it
  status,           -- HELD | LISTED | SOLD
  sold_date, sold_price_cents, notes
)

-- Observed market transactions (the comps — 130point equivalent)
sales(
  id, card_id, source,        -- ebay | pwcc | goldin | import ...
  price_cents, best_offer_flag,-- best-offer-accepted captured explicitly
  sold_date, listing_url, raw_title,
  match_confidence,           -- from Claude; low = needs review
  is_outlier                  -- flagged junk/lot/reprint
)

-- Observed active listings (asks)
listings(id, card_id, source, ask_price_cents, seen_date, listing_url, raw_title)

-- Nightly rollups — the time series the charts read
price_history(
  card_id, date, market_value_cents,   -- e.g. trimmed median of last N sold
  low_cents, high_cents, comp_count, source_mix
)
portfolio_history(date, total_value_cents, cost_basis_cents, unrealized_pl_cents)
index_history(index_id, date, value)   -- personal Card-Ladder-style index

-- Set knowledge for the ID assistant (seeded by Claude, corrected by you)
set_knowledge(
  id, year, brand_set, sport,
  parallels_json,      -- [{name:'Silver', visual:'rainbow shine', serial:null},
                       --  {name:'Red', visual:'red border', serial:299}, ...]
  last_verified
)

-- Config / ops
watchlist(id, card_id, active)         -- which cards to ingest each night
alerts(id, card_id, rule_type, threshold, active, last_fired)
ingest_runs(id, started_at, finished_at, cards_processed, comps_added,
            llm_calls, errors, status)
```

**Notes**
- `cards` is grade-specific because a PSA 10 and a raw copy are different markets — matches how both
  reference tools treat it.
- `sales.best_offer_flag` is a first-class column — capturing the hidden Best-Offer price is the whole
  point of the 130point half.
- `market_value` is a **method, not a fact.** v1 proposal: trimmed median of the last N (say 5–10)
  non-outlier sold comps within a trailing window (say 90 days). Tunable. **Open question ④.**

---

## 6. The overnight pipeline (one night's run)

1. **Wake** at the start of the quiet window.
2. **Gather** — for each `watchlist` card: pull active listings (Browse API), scrape recent sold pages.
   Cache-aware: skip anything already seen.
3. **Match** — Claude maps each raw listing/sale → `cards.id`; writes `match_confidence`; low-confidence
   rows are parked for your morning review, not auto-trusted.
4. **Clean** — dedupe relists, flag lots/reprints/customs as `is_outlier`.
5. **Roll up** — compute per-card `market_value` + `low/high/count`; recompute `portfolio_history` and
   `index_history`.
6. **Alert** — evaluate rules (e.g. "a card I hold moved >10% overnight", "comp under my target buy price").
7. **Log** — write `ingest_runs` row (calls made, comps added, errors).
8. **(Optional) Digest** — Telegram: "Portfolio +2.1% overnight. Top mover: Luka Prizm PSA 10 +$40.
   3 matches need your review."
9. **Sleep.**

Everything the UI shows is produced here. The UI never scrapes or calls Claude live.

---

## 7. Feature roadmap

**MVP (v1) — prove the loop**
- Manual + CSV inventory entry with cost basis.
- **Guided card identification** on add (paste title/photo → visual questions → canonical name).
- Nightly eBay ingest (active + scraped sold) for watchlisted cards.
- Per-card price chart + comp list (the 130point view).
- Portfolio total value over time (the Card Ladder view).
- Basic alerts (% move, price threshold) → Telegram digest.
- Review queue for low-confidence matches.

**v2 — depth**
- Personal **Index** across your holdings/watchlist.
- More sources (PWCC/Goldin/Heritage).
- Population data + cert verification.
- Realized vs unrealized P/L, sale logging.
- Bulk image-based ID (photograph a stack, identify all of them).

**v3 — nice-to-have**
- "Should I sell?" signals; buy-target watch across active listings.
- Set/player rollups; comparisons.

---

## 8. Risks & open questions (bring these to the discussion)

1. **Sold-comp source:** Playwright scraping (free, gray-area, brittle) vs paid RapidAPI wrapper
   (clean, ~$10–30/mo). ← biggest fork.
2. **Which budget** funds the Claude matching — confirm it's the Anthropic **API** (subscription ≠ API credits).
3. **UI stack:** single-container FastAPI + HTML/Alpine (simple) vs React SPA (nicer, heavier).
4. **Market-value formula:** trimmed median / window length / min comp count before we show a number.
5. **Scope of coverage v1:** eBay-only to start? Grades tracked separately (yes, proposed)?
6. **Legal comfort:** personal-use nightly scraping — acceptable to you, or keep strictly to Browse API
   + manual import and skip scraped sold entirely?

## 9. What I'd build first (recommendation)
A thin vertical slice: SQLite schema + manual inventory + **one** watchlisted card ingested nightly
(active via Browse API, sold via scrape), Claude matching, a per-card chart, and a portfolio total.
That proves every layer end-to-end before we widen sources. ~The same shape as giveaway-agent, plus a
read-only web UI.

See **`docs/mockups.html`** for the UI mockups (also published as a shareable artifact for review).
