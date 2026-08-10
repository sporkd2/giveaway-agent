# Card Tracker — Design Doc (Final Draft)

> Your own local **130point + Card Ladder**: build an inventory, track prices over time, and
> ingest market data overnight during quiet hours, on your Claude subscription.
> Single-machine, self-hosted, personal use.

Status: **FINAL DRAFT v3** (reviewed & reworked) · Owner: you · Date: 2026-07-28

**All decisions locked:**
1. **Sold comps via Playwright scraping** — personal-scale, nightly, cached; de-risked by the M0 spike (§9) with a named fallback ladder (§2c).
2. **eBay-only for v1** — other marketplaces are a later phase.
3. **Claude via your subscription** — headless Claude Code (`claude -p`) with a long-lived
   `claude setup-token` OAuth token. See §3.
4. **Deploy target: Synology NAS**, single Docker container. See §4b.
5. **UI stack: FastAPI + server-rendered HTML + Alpine.js + uPlot.** One container, no frontend
   build. The app is read-mostly by design (everything is pre-computed overnight), so a SPA buys
   nothing. See §4.
6. **Market-value formula: pinned for v1.** Trimmed median, 90-day window, minimum-comp floor,
   explicit staleness. See §5b.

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
3. **Overnight ingestion** — scraping + Claude-powered matching runs in a nightly quiet window,
   spending your subscription quota while you sleep.

### Non-goals (for v1)
- Not a marketplace; we never buy/sell/list on your behalf.
- Not multi-tenant or a SaaS — one user, one machine.
- Not out-covering Card Ladder's 14 platforms. eBay first; add sources later.
- Not real-time. Prices refresh once per night — a feature (cost + rate-limit friendly), not a bug.

---

## 2. Data sources — the honest constraints

| Source | Access | Gives us | Cost/limit |
|--------|--------|----------|-----------|
| **eBay Browse API** | Free dev account; app token via client-credentials OAuth (2h expiry, auto-refreshed by `ebay_browse.py`) | **Active** listings / asking prices | 5,000 calls/day free tier |
| **eBay sold comps** | ⚠️ Marketplace Insights API is partner-gated → **scrape sold pages** (Playwright) | Sold prices; Best Offer where extractable (see §2c) | Free; brittle; M0 spike de-risks |
| **CSV / manual import** | You export from eBay orders, a spreadsheet, etc. | Your purchases/sales, cost basis | Free, 100% reliable |
| Other marketplaces (PWCC, Goldin, Heritage) | Scrape/public pages | More comps | **v2** |
| Population (PSA/SGC/BGS) | Cert lookup scrape or manual | Pop counts | **v2** |

**Principles this forces:**
- **Manual/CSV import is the backbone, not a fallback.** It's the only 100%-reliable, ToS-clean
  source of *your* cost basis and true sales. The schema lets a card live entirely on imported
  data with zero scraping, and the import flow is a first-class screen (mockup 07).
- Where we have neither sold nor active data, a card shows **"no recent comps"** — never a fake number.
- Scraping posture: tiny personal volume, nightly cadence, aggressive caching, screenshots kept as
  evidence, data never resold. One advantage we have that datacenter scrapers don't: the NAS sits
  on a **residential home IP**, the least suspicious traffic profile there is.

### 2c. The Best-Offer problem — spike before we build

**Review finding (HIGH, accepted):** eBay's public sold pages often show a Best-Offer sale as the
*original asking price struck through* with a "Best offer accepted" label — the accepted amount may
not be in the public HTML at all. That's the exact gap 130point exists to fill, and our premise
depends on it. So **M0 (§9) is a scrape spike, run before any schema or pipeline code is trusted**:

- **Spike:** fetch sold-search pages for 3 test cards, 5 consecutive nights, from the NAS itself.
- **Pass:** pages load without login/CAPTCHA ≥4/5 nights **and** an accepted-offer price is
  extractable (page HTML, embedded JSON, or item-page fallback).
- **Fallback ladder** (pre-decided, in order):
  - **A. Degrade gracefully:** store the struck listing price with `bo_price_unreliable=1`;
    those rows are **excluded from the market-value median** but still shown (flagged) in comp
    lists. Auction + fixed-price sales (the majority) still price the card.
  - **B. Access trouble:** drop cadence to every 2–3 nights, randomize fetch times within the
    window, keep the residential IP. Re-evaluate after two weeks.
  - **C. Last resort:** a paid sold-data API (~$10–30/mo) behind the same `SourceAdapter`
    interface — a one-module swap, the rest of the system never knows.

---

## 3. Where Claude fits — overnight brain, on your subscription

Claude is the **brain for messy text**, batched overnight; it is not in the interactive hot path
(one carved-out exception: §3b). Jobs:

1. **Listing → canonical card matching.** Raw titles (`2018 Panini Prizm Luka Doncic RC #280
   PSA 10 GEM MINT 🔥🔥`) map to catalog entries; low-confidence matches go to your review queue,
   never silently trusted.
2. **Comp cleanup.** Dedupe relists; flag lots, reprints, customs as outliers.
3. **Import normalization.** Messy CSV/pasted order history → clean inventory rows, previewed
   before commit (mockup 07).
4. **Morning digest** (optional): a short natural-language summary of overnight movers.

**Plumbing (decided):** headless Claude Code on your Pro/Max subscription —
`claude setup-token` once on a desktop → token (`sk-ant-oat01-…`, ~1 yr) → NAS `.env` as
`CLAUDE_CODE_OAUTH_TOKEN` → `brain.py` runs `claude -p "<prompt>" --model haiku --output-format json`.
`brain.py`'s interface stays SDK-shaped so swapping to an API key later is a one-module change.

> ⚠️ **Policy caveat (added after review):** the mechanism works, but calling it "officially
> supported" was too strong. Anthropic's consumer terms (updated Feb 2026) restrict subscription
> OAuth tokens to use with Claude Code / Claude.ai themselves, and reporting suggests enforcement
> against third-party-tool usage is active. An app *scheduling* headless `claude -p` sits in
> disputed territory even though it invokes the real Claude Code CLI. **Verify the current policy
> before relying on M2 nightly runs**; if subscription auth is disallowed or blocked, the swap to
> an Anthropic API key (usage-billed) is that one-module change. (Separately: Anthropic paused,
> but may revive, a separate metered pool for headless use.)

**Quota budgeting (corrected after review):**
- Assume the nightly batch shares **both** limits with your daytime use: the 5-hour rolling window
  *and* a weekly cap. (Anthropic has changed these limits repeatedly; the design assumes both exist
  and treats published numbers as unstable.) The quiet window avoids 5-hour collisions; the weekly
  pool is protected by the token budget below.
- **Budget tokens, not calls.** Each `claude -p` invocation carries a fixed overhead (system prompt
  + tool schemas, ~10–20k tokens) that dominates per-title cost — so fewer, larger batches win:
  **~25–50 titles per prompt**. A night of ~500 new titles ≈ 10–20 Haiku calls.
- **`NIGHTLY_LLM_TOKEN_BUDGET`** (config) is a hard stop. When it's hit, remaining titles stay
  `PENDING` in `raw_observations` and are matched tomorrow; the UI shows "pending match" and never
  blocks. The ingest log records tokens spent per run.
- **Cache is structural:** a title is matched once, ever — `raw_observations` keyed by
  `(source, source_item_id)` with a normalized-title match memo (§5) means steady-state nights
  re-match almost nothing.
- Haiku for matching; escalate only ambiguous leftovers to Sonnet.

### 3b. Card identification assistant (the carved-out interactive path)

You shouldn't need to be a parallels expert. A single card number can exist as Base, Silver,
Red /299, Blue /199, Gold /10, Black 1/1, plus retail exclusives — and the wrong parallel tracks
the wrong market by 100x.

**Adding a card is a guided conversation, not a form** (mockup 05):

1. **Start from whatever you have** — a photo, a pasted eBay title, or "2018 prizm luka rookie."
2. **Claude narrows it down** with *visual* questions a non-expert can answer ("Is the background
   shiny/rainbow or plain?", "Is there a number like /299 stamped on it?") — never jargon-first.
3. **Disambiguation screen** shows remaining candidates side by side with plain-English
   descriptions and **rough value tiers** so a wrong pick is visibly wrong. Value tiers come from
   `set_knowledge` (relative tier + serial info) and, for cards already tracked, last rollup
   values; for unknown cards v1 shows tier language ("chase tier — typically 3–6× base")
   rather than fake dollar figures. A synchronous one-shot comp lookup is a **v2** upgrade here.
4. **Canonical naming + nightly search queries are generated, not typed** — written to `cards`
   and `watchlist.search_query`.

**Architecture carve-out (fixes a v2 contradiction):** the web UI is read-only over pre-computed
rows *except* this path: `web/server.py → brain.py` runs synchronous `claude -p` calls (photos
passed as file attachments). A handful of daytime calls is negligible against the window. The same
identification skill is the overnight matcher's brain — one skill, two entry points.
`set_knowledge` caches per-set parallel checklists (seeded by Claude, corrected by you) so repeat
adds from the same set get cheaper and don't re-ask.

---

## 4. Architecture

Mirrors the giveaway-agent stack (single Docker container, same deploy story) plus a small web UI.

```
                    ┌────────────────────────────────────────────┐
                    │  Nightly scheduler (APScheduler, cron)      │
                    │  quiet window 01:00–06:00 (TZ-aware)        │
                    └───────────────┬────────────────────────────┘
                                    │ per watchlist entry (search_query)
     ┌──────────────────────────────┼──────────────────────────────┐
     ▼                              ▼                               ▼
eBay Browse API            Sold-comp scraper                 CSV / manual import
(active asks;              (Playwright, eBay sold;           (your data; Claude-
 token auto-refresh)        screenshots kept)                 normalized, previewed)
     └──────────────┬───────────────┴───────────────┬─────────────┘
                    ▼                                │
        raw_observations (staging: PENDING)          │
                    │                                │
                    ▼                                ▼
        Claude brain (batch match/dedupe) ──► SQLite (canonical + observations + rollups)
                    │                                │
                    ▼                     ┌──────────┼─────────────┐
        review queue (NEEDS_REVIEW)       ▼          ▼              ▼
                                   nightly rollup  alerts     morning digest
                                   (market value,  (rules →   (Telegram)
                                    portfolio)      notify)
                                                     │
                                                     ▼
                              Web UI — FastAPI + HTML/Alpine + uPlot
                              read-only over pre-computed rows
                              (exception: guided card-ID path → brain.py, §3b)
```

### Components
```
app/
  main.py            # boot, scheduler wiring (same pattern as giveaway-agent)
  scheduler.py       # quiet-hours window, TZ-aware
  config.py          # env + yaml
  store.py           # SQLite access; all writes UPSERT/idempotent
  models.py          # dataclasses
  brain.py           # Claude via headless `claude -p` subprocess (SDK-shaped interface)
  sources/
    base.py          # SourceAdapter interface (so fallback C in §2c is a drop-in)
    ebay_browse.py   # active listings; owns Browse-token mint/refresh (2h expiry, 401 retry)
    ebay_sold.py     # sold comps via Playwright; screenshots to data/screenshots
    imports.py       # CSV / paste import + normalization preview
  pipeline/
    ingest.py        # orchestrate a night's run; resumable (staging-table driven)
    rollup.py        # daily market value + portfolio (index: v2)
    alerts.py        # rule evaluation
  web/
    server.py        # FastAPI: UI + JSON; owns the synchronous card-ID path (§3b)
    static/          # evolved from docs/mockups.html
  notifier.py        # Telegram digest (reused)
data/
  cards.db, screenshots/
```

### Tech notes
- Python + SQLite + APScheduler + Playwright, plus Node + Claude Code CLI
  (`npm i -g @anthropic-ai/claude-code`) in the image for the subscription brain.
- **UI (decided):** FastAPI + server-rendered HTML + Alpine.js + uPlot. Read-mostly app,
  daily-granularity charts — a SPA and frontend build would be pure overhead.

### 4b. Synology deployment

```yaml
# docker-compose.yml (sketch)
services:
  card-tracker:
    build: .
    restart: unless-stopped
    env_file: .env   # CLAUDE_CODE_OAUTH_TOKEN, EBAY_APP_ID, EBAY_CERT_ID,
                     # QUIET_WINDOW, NIGHTLY_LLM_TOKEN_BUDGET, TZ, TELEGRAM_*
    ports:
      - "8130:8130"           # web UI → http://<nas-ip>:8130 (LAN only)
    volumes:
      - ./config:/app/config:ro
      - ./data:/app/data
```

- Folder `/volume1/docker/card-tracker`; Container Manager → Project, or SSH
  `docker compose up -d --build` — identical to your giveaway-agent workflow.
- **One-time desktop step:** `claude setup-token` (needs a browser), paste into NAS `.env`.
  Token ~1 yr; the digest warns when auth starts failing so renewal isn't a surprise.
- **LAN-only UI** — no auth story in v1; Synology reverse proxy if you ever want remote.
- **`TZ` matters** — the quiet window must be *your* night.
- **Resources:** Chromium ~1 GB RAM while scraping; scraper runs sequentially, one card at a
  time, keeping the footprint flat on a Plus-series NAS.

---

## 5. Data model (constraints are the feature)

The review's sharpest finding: the v2 schema couldn't hold a pending night and couldn't survive a
re-run. Fixed by (a) a staging table and (b) uniqueness everywhere — the same
`INSERT OR IGNORE` pattern giveaway-agent's `seen_giveaways` already uses.

```sql
-- Canonical catalog: one row per distinct card+grade market
cards(
  id INTEGER PRIMARY KEY,
  player, year, brand_set, card_number, parallel, variation,
  grade,               -- 'RAW', 'PSA 10', 'BGS 9.5', ...
  sport, rookie_flag, image_url,
  canonical_title,     -- derived, never hand-typed
  UNIQUE(player, year, brand_set, card_number, parallel, variation, grade)  -- matcher is get-or-create
)

-- STAGING + match cache + review queue, all in one (new in v3)
raw_observations(
  id INTEGER PRIMARY KEY,
  source, source_item_id,        -- eBay item ID — the dedupe key
  kind,                          -- SOLD | ACTIVE
  raw_title, price_cents, currency,
  bo_flag, bo_price_unreliable,  -- §2c fallback A
  observed_date, listing_url, screenshot_path,
  card_id,                       -- NULL until matched
  match_confidence,
  status,                        -- PENDING | MATCHED | NEEDS_REVIEW | REJECTED
  reviewed_by_user,
  UNIQUE(source, source_item_id, kind) -- re-runs are no-ops; kind is in the key so an
                                     -- item seen ACTIVE can still record its later SOLD
)
-- Gather writes here first; a crash between Gather and Match loses nothing.
-- Also the match cache: normalized-title hash → card_id memo lives on these rows,
-- so a previously-seen title is never re-sent to Claude.

-- Promoted, clean market data (written only from MATCHED observations; idempotent)
sales(
  id, observation_id UNIQUE,     -- provenance, exactly-once promotion
  card_id, source, price_cents, currency,
  best_offer_flag, bo_price_unreliable,
  sold_date, listing_url, is_outlier
)
listings(
  id, observation_id UNIQUE,
  card_id, source, ask_price_cents, currency, seen_date, listing_url
)
-- v1 medians consider USD rows only; other currencies stored but excluded.

-- What YOU own
inventory_items(
  id, card_id, quantity,
  acquired_date, cost_basis_cents, source,
  status,              -- HELD | LISTED | SOLD
  sold_date, sold_price_cents, notes
)

-- Nightly rollups — the time series the charts read (PKs make re-runs overwrite, not duplicate)
price_history(
  card_id, date, market_value_cents, low_cents, high_cents,
  comp_count, stale_days,          -- §5b staleness surfaced to the UI
  PRIMARY KEY(card_id, date)
)
portfolio_history(
  date PRIMARY KEY, total_value_cents, cost_basis_cents, unrealized_pl_cents
)
index_history(index_id, date, value, PRIMARY KEY(index_id, date))   -- v2

-- Set knowledge for the ID assistant (seeded by Claude, corrected by you)
set_knowledge(
  id, year, brand_set, sport,
  parallels_json,      -- [{name, visual, serial, tier}] — tier drives §3b value language
  last_verified
)

-- Config / ops
watchlist(
  id, card_id UNIQUE, active,
  search_query         -- generated at add-time (§3b); what the nightly gather actually runs
)
alerts(id, card_id, rule_type, threshold, active, last_fired)
ingest_runs(id, started_at, finished_at, cards_processed, comps_added,
            llm_calls, llm_tokens, errors, status)
```

### 5b. Market value — the pinned v1 formula

For card *C* on date *D* (computed in the nightly rollup, never live):

1. Take `sales` rows for *C*: `is_outlier = 0`, `bo_price_unreliable = 0`, `currency = 'USD'`,
   `sold_date` in `[D−90d, D]`, newest first, **max 10**. (The confidence filter — ≥ 0.8 or
   user-confirmed — is enforced upstream at promotion, §6 step 4: only such observations ever
   become `sales` rows, so the formula needs no confidence column here.)
2. If **≥ 5** comps: drop the single highest and lowest (trim), median the rest.
   If **3–4** comps: plain median.
3. If **< 3** comps: carry forward the last computed value with `stale_days` incrementing;
   after **30 stale days** → `NULL`, and the UI shows **"no recent comps"** with the last known
   value and its date, visibly stale — never a confident-looking number.

`low/high` = min/max of the window used. Every parameter (90d, 10, 3, 30) is a config knob;
the formula itself is not revisited until real data says so.

---

## 6. The overnight pipeline (idempotent by construction)

1. **Wake** at quiet-window start (TZ-aware).
2. **Gather** — per active `watchlist` row, run its `search_query`: Browse API actives (token
   auto-refresh mid-run) + Playwright sold scrape → `INSERT OR IGNORE` into `raw_observations`.
   Already-seen item IDs are no-ops. A crash here costs nothing; re-run resumes.
3. **Match** — batch `PENDING` rows to Claude (~25–50 titles/prompt) until done **or**
   `NIGHTLY_LLM_TOKEN_BUDGET` is hit; write `card_id` + confidence; low-confidence →
   `NEEDS_REVIEW` (your morning queue), leftovers stay `PENDING` for tomorrow.
4. **Promote** — `MATCHED` observations → `sales`/`listings` (UNIQUE `observation_id` =
   exactly-once), outlier flagging (lots/reprints/relists).
5. **Roll up** — recompute `price_history` (§5b) and `portfolio_history` for today; PK overwrite
   semantics make manual re-runs safe. (`index_history`: v2.)
6. **Alert** — v1 rules: "a card I hold moved > X% overnight," "market value crossed threshold."
   (Buy-target watching across active listings: v3.)
7. **Log** — `ingest_runs` row: counts, LLM calls **and tokens**, errors, status.
8. **Digest** (optional) — Telegram: "Portfolio +2.1%. Top mover: Luka Prizm PSA 10 +$40.
   3 matches need review. Scrape health: OK."
9. **Sleep.**

Failure posture: every step is resumable from the staging table; scrape failure is **loud**
(digest + dashboard banner: "values from Jul 27"), never a silently flat chart.

---

## 7. Feature roadmap

**v1 (MVP)** — prove the loop
- Guided card identification on add (§3b) — tier-based value language.
- CSV import with Claude normalization + preview/confirm screen.
- Nightly eBay ingest (Browse actives + scraped solds) for watchlisted cards.
- Per-card price chart + comp list, Best-Offer flagged (130point view).
- Comps lookup as a first-class screen — search any tracked card, see comps + median; watch it
  without owning it (`watchlist` ≠ `inventory`).
- Portfolio value over time (Card Ladder view); mark-sold flow on inventory rows.
- Alerts screen (create/toggle % + threshold rules) → Telegram digest.
- Review queue for low-confidence matches; empty/stale states everywhere data can be missing.

**v2** — depth: personal Index, more sources (PWCC/Goldin/Heritage), population/cert data,
realized P/L reporting, synchronous comp lookup inside add-flow, bulk photo ID.

**v3** — judgment: "should I sell?" signals, buy-target watch on active listings, set/player
rollups.

---

## 8. Risks (all with named mitigations)

| Risk | Mitigation |
|------|-----------|
| Best-Offer price not in public sold HTML (the 130point premise) | **M0 spike before building**; fallback ladder §2c (degrade→cadence→paid API), all behind `SourceAdapter` |
| eBay bot detection blocks the scraper | Residential NAS IP, nightly-only, sequential, randomized timing; ladder step B/C |
| Scraper breaks on markup changes | Isolated module; fails loudly into digest + dashboard banner |
| Subscription limits change (5-hr/weekly/metered pool) | Token-budgeted nightly cap; `PENDING` carryover; `brain.py` one-module swap to API key |
| Subscription-token policy disallows app-scheduled headless use (§3 caveat) | Same one-module swap to an API key; check policy before M2 |
| OAuth token expiry (~1 yr) | Digest warns on auth failures |
| Duplicate/corrupt data from re-runs | UNIQUE keys + staging + PK-overwrite rollups (§5) — idempotent by construction |

Open questions: **none blocking.** Remaining tunables (formula parameters, alert defaults) have
pinned v1 values and config knobs.

## 9. Build plan (milestones with exit criteria)

- **M0 — Scrape spike** *(~1 evening + 5 unattended nights, on the NAS)*: §2c spike. Exit:
  go/no-go on Best-Offer capture; fallback A/B/C selected. **Nothing else starts until this reports.**
- **M1 — Walking skeleton**: schema + migrations, manual/CSV inventory with import preview,
  web UI shell (Dashboard + Inventory reading rollups computed from imported data alone). Exit:
  your real collection loaded, portfolio value charted from cost basis + manual comps.
- **M2 — The loop**: Browse + sold scraper → `raw_observations` → Claude matcher (token-budgeted)
  → promote → rollup → digest, for **one** watchlisted card; review queue UI. Exit: 7 consecutive
  nights of unattended runs with correct, non-duplicated comps and honest failure banners.
- **M3 — Breadth**: guided add-flow, comps-lookup screen, alerts screen, watch-without-owning,
  mark-sold. Exit: full v1 feature list live for your whole collection.
- **M4 — Polish**: empty/stale states, mobile pass on the ledger, screenshot evidence links.

See **`docs/mockups.html`** for the eight UI mockups (also published as a shareable artifact).
