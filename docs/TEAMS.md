# Configuring the bot for any team

This bot is parameterized entirely by config — **no code changes are needed to run it for a
different team.** This guide walks through every file you touch and what goes in it.

## What's per-person vs. per-team

| Scope | File | Committed to git? | What it holds |
|-------|------|-------------------|---------------|
| **Per-team** | `config/teams/<team>.yaml` | ✅ yes | which pages to watch, keywords, social handles |
| **Per-person** | `.env` | ❌ no (git-ignored) | API keys, Telegram token + your chat id, which team to load |
| **Per-person** | `config/profile.yaml` | ❌ no (git-ignored) | your name/address/email used to prefill forms |
| Local runtime | `data/` | ❌ no (git-ignored) | SQLite DB + screenshots |

Anyone cloning the repo gets the team configs and the `*.example` templates, but never your keys
or personal data — those stay on your machine.

## Step 1 — create the team config

Copy the template and edit it. The filename (without `.yaml`) is the team's id:

```bash
cp config/teams/_template.yaml config/teams/redsox.yaml
```

Then edit `config/teams/redsox.yaml`:

```yaml
display_name: "Boston Red Sox"        # shown in Telegram status messages

website:
  enabled: true
  urls:                               # the pages polled each cycle — add as many as you want
    - "https://www.mlb.com/redsox/tickets/promotions"
    - "https://www.mlb.com/redsox/tickets/specials"
  keywords:                           # hints to the brain for what counts as a giveaway
    - giveaway
    - sweepstakes
    - enter to win
    - free
    - drawing

social:                              # all disabled by default — see README "Extending the social adapters"
  twitter:   { enabled: false, handle: "RedSox" }
  instagram: { enabled: false, handle: "redsox" }
  facebook:  { enabled: false, page: "RedSox" }
```

**Finding the right URLs:** most MLB teams expose giveaways under
`https://www.mlb.com/<team>/tickets/promotions` and `.../specials`. Open the team's site, find the
page(s) that list giveaways/sweepstakes, and paste those URLs. Pages that need a login or that
render entirely client-side may not yield content — prefer the public promotions landing pages.

**`keywords`** narrow what the brain treats as a giveaway on a busy page. The defaults
(`giveaway`, `sweepstakes`, `enter to win`, `free`, `drawing`) work for most teams; add team- or
promo-specific terms if you find it missing entries or flagging non-giveaways.

## Step 2 — point `.env` at your team

```bash
cp .env.example .env        # only needed the first time
```

Set `TEAM` to the filename you chose in Step 1, and fill in your keys:

```ini
TEAM=redsox

ANTHROPIC_API_KEY=sk-ant-...
ANTHROPIC_MODEL=claude-sonnet-4-6

TELEGRAM_BOT_TOKEN=123456:ABC-DEF...
TELEGRAM_CHAT_ID=123456789      # YOUR personal chat id, NOT the bot's id (see below)

POLL_INTERVAL_MINUTES=30
LOG_LEVEL=INFO
```

> ⚠️ **`TELEGRAM_CHAT_ID` must be _your_ numeric chat id, not the bot's.** The digits before the
> colon in your bot token are the *bot's* id — using that makes the bot try to message itself and
> fail with `403 Forbidden: the bot can't send messages to the bot`. To get your real id: message
> your bot once, then open `https://api.telegram.org/bot<TOKEN>/getUpdates` and copy
> `result[].message.chat.id`.

## Step 3 — set your profile

```bash
cp config/profile.example.yaml config/profile.yaml
```

Fill in the details giveaways tend to ask for (name, email, phone, address, date of birth). Any
field the bot can't confidently map to a form is asked over Telegram and **remembered** after you
answer, so it stops re-asking.

## Step 4 — create the Telegram bot

1. Message [@BotFather](https://t.me/BotFather) → `/newbot` → copy the token into
   `TELEGRAM_BOT_TOKEN`.
2. Send your new bot any message.
3. Open `https://api.telegram.org/bot<TOKEN>/getUpdates`, copy your numeric `chat.id`, and put it
   in `TELEGRAM_CHAT_ID`.

Only that chat id can command the bot — messages from anyone else are ignored.

## Step 5 — run

```bash
docker compose up -d --build
docker compose logs -f
```

On boot the bot sends you a "✅ giveaway-agent is up for …" message. Any time after, send it
**`/ping`** (or `/status`) for a live status: team, pages watched, poll interval, time since last
poll, and entry counts.

> **Note:** the app code is baked into the image at build time (only `config/` and `data/` are
> live-mounted). After editing code, re-run with `--build`. After editing only `.env` or the team
> yaml, `docker compose up -d` (no `--build`) is enough to pick up the change.

## Running several teams at once

Each team needs its own container with its own `.env` (different `TEAM`, and ideally its own
Telegram bot + chat). The simplest approach is one copy of the repo per team, or add extra services
to `docker-compose.yml` each with its own `env_file` and `container_name`.
