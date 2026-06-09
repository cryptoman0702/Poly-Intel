from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Callable

import aiohttp

from poly_intel.config import RTDS_WS
from poly_intel.trades.probability import enrich_trade
from poly_intel.trades.volume import trade_volume_usd

logger = logging.getLogger(__name__)

TradeHandler = Callable[[dict[str, Any]], None]


def parse_rtds_trade(message: dict[str, Any], *, min_volume_usd: float) -> dict[str, Any] | None:
    if message.get("topic") != "activity" or message.get("type") != "orders_matched":
        return None
    payload = message.get("payload") or {}
    size = float(payload.get("size") or 0)
    price = float(payload.get("price") or 0)
    volume_usd = trade_volume_usd(size, price)
    if volume_usd < min_volume_usd:
        return None

    ts = payload.get("timestamp")
    if isinstance(ts, (int, float)) and ts > 1_000_000_000_000:
        trade_timestamp = int(ts // 1000)
    else:
        trade_timestamp = int(ts or 0)

    wallet = (payload.get("proxyWallet") or "").strip()
    if not wallet:
        return None

    return enrich_trade({
        "transaction_hash": payload.get("transactionHash") or "",
        "proxy_wallet": wallet,
        "side": payload.get("side") or "",
        "size": size,
        "price": price,
        "volume_usd": volume_usd,
        "condition_id": payload.get("conditionId"),
        "slug": payload.get("slug"),
        "title": payload.get("title"),
        "outcome": payload.get("outcome"),
        "asset_id": payload.get("asset"),
        "event_slug": payload.get("eventSlug"),
        "trader_name": payload.get("name") or payload.get("pseudonym"),
        "trade_timestamp": trade_timestamp,
        "source": "rtds",
    })


async def stream_rtds_trades(
    handler: TradeHandler,
    *,
    min_volume_usd: float,
    reconnect_delay: float = 3.0,
) -> None:
    """Subscribe to global activity/orders_matched and invoke handler for large trades."""
    subscribe_msg = {
        "action": "subscribe",
        "subscriptions": [{"topic": "activity", "type": "orders_matched"}],
    }

    while True:
        try:
            async with aiohttp.ClientSession() as session:
                async with session.ws_connect(RTDS_WS, heartbeat=5) as ws:
                    await ws.send_str(json.dumps(subscribe_msg))
                    logger.info("RTDS connected — streaming orders_matched (min $%s)", min_volume_usd)

                    async for msg in ws:
                        if msg.type == aiohttp.WSMsgType.TEXT:
                            try:
                                data = json.loads(msg.data)
                            except json.JSONDecodeError:
                                continue
                            trade = parse_rtds_trade(data, min_volume_usd=min_volume_usd)
                            if trade:
                                handler(trade)
                        elif msg.type in (
                            aiohttp.WSMsgType.CLOSED,
                            aiohttp.WSMsgType.ERROR,
                        ):
                            break
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("RTDS disconnected: %s — reconnecting in %ss", exc, reconnect_delay)
            await asyncio.sleep(reconnect_delay)
