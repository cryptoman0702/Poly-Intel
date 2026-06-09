from __future__ import annotations

from dataclasses import dataclass
from typing import Any

EVENT_LABELS = {
    "smart_wallet_buy": "Smart Wallet Alert",
    "whale_buy": "Whale buy",
    "smart_cluster_entry": "Smart wallets clustered",
    "position_building": "Position building",
    "spread_tightened": "Spread tightened",
}


@dataclass
class AlertEvent:
    event_type: str
    headline: str
    detail: str
    dedup_key: str
    slug: str | None = None
    wallet: str | None = None
    trade: dict[str, Any] | None = None
    extra: dict[str, Any] | None = None
