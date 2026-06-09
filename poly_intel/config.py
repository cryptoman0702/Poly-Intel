from __future__ import annotations

import os
from pathlib import Path

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass

GAMMA_API = "https://gamma-api.polymarket.com"
DATA_API = "https://data-api.polymarket.com"
RTDS_WS = "wss://ws-live-data.polymarket.com"
CLOB_WS = "wss://ws-subscriptions-clob.polymarket.com/ws/market"

USER_AGENT = "PolyIntel/1.0 (+https://github.com/poly-intel)"

DEFAULT_DB_PATH = Path(os.environ.get("POLY_INTEL_DB", "data/poly_intel.db"))
DEFAULT_MIN_VOLUME_USD = float(os.environ.get("POLY_INTEL_MIN_VOLUME", "1000"))
MARKET_SYNC_INTERVAL_SEC = int(os.environ.get("POLY_INTEL_SYNC_INTERVAL", "300"))
DATA_API_POLL_INTERVAL_SEC = float(os.environ.get("POLY_INTEL_POLL_INTERVAL", "2"))
GAMMA_PAGE_LIMIT = 100
CLOB_WS_BATCH_SIZE = 500

# Telegram event alerts (not per-trade): TELEGRAM_BOT_TOKEN + TELEGRAM_CHAT_ID
WHALE_MIN_USD = float(os.environ.get("POLY_INTEL_WHALE_MIN", "5000"))
PROFITABLE_SCORE_MIN = float(
    os.environ.get("POLY_INTEL_PROFITABLE_SCORE_MIN")
    or os.environ.get("PROFITABLE_SCORE_MIN", "50")
)
CLUSTER_MIN_WALLETS = int(os.environ.get("POLY_INTEL_CLUSTER_MIN", "3"))
CLUSTER_WINDOW_SEC = int(os.environ.get("POLY_INTEL_CLUSTER_WINDOW", str(6 * 3600)))
POSITION_BUILD_MIN_BUYS = int(os.environ.get("POLY_INTEL_BUILD_MIN_BUYS", "3"))
POSITION_BUILD_WINDOW_SEC = int(os.environ.get("POLY_INTEL_BUILD_WINDOW", str(7 * 86400)))
SPREAD_TIGHTEN_RATIO = float(os.environ.get("POLY_INTEL_SPREAD_TIGHTEN", "0.35"))
COPYABLE_MIN_TRADES = int(os.environ.get("POLY_INTEL_COPYABLE_MIN_TRADES", "100"))
COPYABLE_MIN_SAMPLE = int(os.environ.get("POLY_INTEL_COPYABLE_MIN_SAMPLE", "30"))
# Min seconds between full wallet score recomputes (dashboard / CLI still read cache)
SCORE_RECOMPUTE_MIN_INTERVAL_SEC = int(
    os.environ.get("POLY_INTEL_SCORE_RECOMPUTE_INTERVAL", "120")
)
ENTRY_BACKFILL_BATCH = int(os.environ.get("POLY_INTEL_ENTRY_BACKFILL_BATCH", "3000"))
ENTRY_FILL_BATCH = int(os.environ.get("POLY_INTEL_ENTRY_FILL_BATCH", "2000"))

# Paper mirror copy: delay before quoting market price at copy time
MIRROR_COPY_DELAY_SEC = float(os.environ.get("MIRROR_COPY_DELAY_SEC", "5"))
MIRROR_COPY_DELAY_MIN = float(os.environ.get("MIRROR_COPY_DELAY_MIN", "3"))
MIRROR_COPY_DELAY_MAX = float(os.environ.get("MIRROR_COPY_DELAY_MAX", "7"))


def mirror_copy_delay_sec() -> float:
    """Simulated bot execution delay (seconds) before copy fill quote."""
    import random

    lo = min(MIRROR_COPY_DELAY_MIN, MIRROR_COPY_DELAY_MAX)
    hi = max(MIRROR_COPY_DELAY_MIN, MIRROR_COPY_DELAY_MAX)
    if lo < hi:
        return random.uniform(lo, hi)
    return MIRROR_COPY_DELAY_SEC
