from __future__ import annotations

import logging
import time
from typing import Any, Callable

import httpx

from poly_intel.config import DATA_API
from poly_intel.http_client import make_client
from poly_intel.trades.probability import enrich_trade
from poly_intel.trades.volume import trade_volume_usd

logger = logging.getLogger(__name__)

TradeHandler = Callable[[dict[str, Any]], None]


def parse_data_api_trade(row: dict[str, Any], *, min_volume_usd: float) -> dict[str, Any] | None:
    size = float(row.get("size") or 0)
    price = float(row.get("price") or 0)
    volume_usd = trade_volume_usd(size, price)
    if volume_usd < min_volume_usd:
        return None

    wallet = (row.get("proxyWallet") or "").strip()
    if not wallet:
        return None

    return enrich_trade({
        "transaction_hash": row.get("transactionHash") or "",
        "proxy_wallet": wallet,
        "side": row.get("side") or "",
        "size": size,
        "price": price,
        "volume_usd": volume_usd,
        "condition_id": row.get("conditionId"),
        "slug": row.get("slug"),
        "title": row.get("title"),
        "outcome": row.get("outcome"),
        "asset_id": row.get("asset"),
        "event_slug": row.get("eventSlug"),
        "trader_name": row.get("name") or row.get("pseudonym"),
        "trade_timestamp": int(row.get("timestamp") or 0),
        "source": "data_api",
    })


def poll_data_api_trades(
    handler: TradeHandler,
    *,
    min_volume_usd: float,
    interval_sec: float,
    seen: set[str],
) -> None:
    """
    Poll data-api /trades with server-side CASH filter when possible.
    Dedupes via `seen` set of composite keys.
    """
    params = {
        "limit": 100,
        "filterType": "CASH",
        "filterAmount": str(int(min_volume_usd)),
        "takerOnly": "false",
    }

    with make_client() as client:
        while True:
            try:
                rows = client.get(f"{DATA_API}/trades", params=params).json()
                if isinstance(rows, list):
                    for row in rows:
                        trade = parse_data_api_trade(row, min_volume_usd=min_volume_usd)
                        if not trade:
                            continue
                        key = (
                            f"{trade['transaction_hash']}:"
                            f"{trade['proxy_wallet']}:{trade['asset_id']}:"
                            f"{trade['trade_timestamp']}"
                        )
                        if key in seen:
                            continue
                        seen.add(key)
                        handler(trade)
            except httpx.HTTPError as exc:
                logger.warning("Data API poll error: %s", exc)
            time.sleep(interval_sec)
