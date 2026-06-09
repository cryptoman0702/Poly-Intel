# Poly-Intel

Python + SQLite monitor for Polymarket: sync active markets from the Gamma API, then stream trades **≥ $1,000** notional in real time with wallet attribution.

## Setup

```bash
cd Poly-Intel
python -m venv .venv
.venv\Scripts\activate   # Windows
pip install -r requirements.txt
```

## Usage

### 1. Sync active markets

Fetches `https://gamma-api.polymarket.com/events` and `/markets`, stores:

`market_id`, `slug`, `title`, `category`, `outcomes`, `token_ids`, `volume`, `liquidity`, `end_date`, `status`

```bash
python -m poly_intel sync
python -m poly_intel markets
```

### 2. Telegram event alerts (optional)

Alerts fire on **useful events only** — not every large trade.

| Event | Trigger |
|-------|---------|
| Smart Wallet Alert | Copyable or high-score wallet (≥55) opens BUY — **enabled by default** |
| Whale buy | BUY ≥ $5,000 (off by default) |
| Smart cluster | 3+ profitable scored wallets BUY same market (6h) (off) |
| Position building | 3+ BUYs, low sells, over 2h+ (off) |
| Spread tightened | 1h price range collapses vs 24h (off) |

Enable or disable each signal on the dashboard **Alerts** tab (saved in SQLite; applies while `run` is active).

Setup: [@BotFather](https://t.me/BotFather) → token, message bot → `getUpdates` for chat id → `.env`:

```env
TELEGRAM_BOT_TOKEN=your_token
TELEGRAM_CHAT_ID=your_chat_id
```

```bash
python -m poly_intel telegram-test
python -m poly_intel run
```

Each qualifying signal sends a Telegram alert. Events are stored in `detected_events` in SQLite.

### 3. Monitor + dashboard (one command)

```bash
python -m poly_intel run
```

Opens **http://127.0.0.1:5050** and starts the trade bot in the background. Options:

```bash
python -m poly_intel run --min-volume 5000
python -m poly_intel run --port 8080 --verbose-trades
python -m poly_intel run --no-telegram
```

### 4. Separate commands (optional)

```bash
python -m poly_intel monitor          # trades only (terminal output)
python -m poly_intel dashboard        # UI only (needs existing data / monitor elsewhere)
```

### 5. Wallet leaderboard & smart scoring

**Leaderboard** — top 100 wallets by volume, trade count, or average trade size:

```bash
python -m poly_intel leaderboard
python -m poly_intel leaderboard --sort trade_count
python -m poly_intel leaderboard --sort avg_size
```

**Entry tracking** — every large BUY stores entry price; after 1h / 6h / 24h the system records forward price and move % (e.g. bought YES @ 42%, 1h later 46% → +4%).

**Smart score** (uncapped) — from average move after entry, entry win rate, trade depth, and sample size. **Copyable** wallets need 100+ trades, 30+ matured entries, positive avg move, and consistent behavior (filters volume-only and lucky-trade profiles).

```bash
python -m poly_intel smart-wallets
python -m poly_intel smart-wallets --copyable-only
```

The dashboard **Smart wallets** panel shows the same ranking (auto-updates when new trades arrive).

**Web UI** is a Flask app (factory + blueprints), not a single HTML file:

```
poly_intel/dashboard/
  factory.py              # create_app()
  blueprints/pages.py     # /
  blueprints/api.py       # /api/v1/*
  services/dashboard.py   # query layer
  templates/              # layouts, components, panels
  static/css/             # variables, layout, components
  static/js/              # ES modules (api, tabs, sort, render/*)
```

REST: `GET /api/v1/dashboard` (full payload), `/stats`, `/markets`, `/trades`, `/wallets`, `/smart-wallets`, `/events`, `/health`. Legacy: `GET /api/dashboard`.

| Signal | Points (max) |
|--------|----------------|
| Avg price move after entry (1h/6h/24h) | +40 |
| Entry win rate | +35 |
| Trade depth (100+ trades) | +15 |
| Matured entry sample | +10 |
| Consistent moves (low std dev) | +8 |
| One lucky trade / low sample / wash | penalties |

### 6. Query stored trades by wallet (CLI)

```bash
python -m poly_intel wallets
python -m poly_intel trades
python -m poly_intel trades --wallet 0x370c671980712b4014fc6900766c0c6c66923eb1
python -m poly_intel stats
```

## Configuration

| Variable | Default | Description |
|----------|---------|-------------|
| `POLY_INTEL_DB` | `data/poly_intel.db` | SQLite path |
| `POLY_INTEL_MIN_VOLUME` | `1000` | USD threshold |
| `POLY_INTEL_SYNC_INTERVAL` | `300` | Market refresh (seconds) |
| `POLY_INTEL_POLL_INTERVAL` | `2` | Data API poll interval |
| `TELEGRAM_BOT_TOKEN` | — | Bot token from @BotFather |
| `TELEGRAM_CHAT_ID` | — | Your chat or group id |
| `POLY_INTEL_TELEGRAM` | `1` | Set `0` to disable alerts |

## Architecture

```
Gamma API (/events, /markets)  →  SQLite markets
RTDS WebSocket (orders_matched)  →  filter size×price ≥ min  →  SQLite trades
Data API (/trades?filterType=CASH)  →  dedupe backup  →  SQLite trades
                                              └→ Event detector → Telegram (signals only)
```

Trade notional: `volume_usd = size × price` (shares × price per share).

Database file: `data/poly_intel.db` (created automatically).

Dashboard + monitor: `python -m poly_intel run` → http://127.0.0.1:5050

### Performance (large databases)

SQLite stays fast by:

- **Incremental scoring** — each new trade re-scores only that wallet (not all 12k+ wallets).
- **Throttled full recompute** — dashboard reads cached `wallet_scores`; full rebuild at most every `POLY_INTEL_SCORE_RECOMPUTE_INTERVAL` seconds (default 120).
- **Batched entry backfill** — forward prices filled in chunks (`POLY_INTEL_ENTRY_FILL_BATCH`).
- **Indexes** on `(proxy_wallet, trade_timestamp)` and `(slug, trade_timestamp)`.

Force a full refresh: `python -m poly_intel smart-wallets --force`
