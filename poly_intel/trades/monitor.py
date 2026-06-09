from __future__ import annotations

import asyncio
import logging
import threading
from typing import Any

from poly_intel.config import (
    DATA_API_POLL_INTERVAL_SEC,
    DEFAULT_MIN_VOLUME_USD,
    MARKET_SYNC_INTERVAL_SEC,
)
from poly_intel.alerts.events import EventDetector
from poly_intel.alerts.telegram import TelegramNotifier
from poly_intel.db import Database
from poly_intel.markets.sync import sync_markets
from poly_intel.trades.data_api import poll_data_api_trades
from poly_intel.trades.probability import enrich_trade
from poly_intel.trades.rtds import stream_rtds_trades

logger = logging.getLogger(__name__)


class TradeMonitor:
    def __init__(
        self,
        db: Database,
        *,
        min_volume_usd: float = DEFAULT_MIN_VOLUME_USD,
        enable_data_api_poll: bool = True,
        quiet: bool = False,
        telegram: TelegramNotifier | None = None,
        enable_telegram: bool = True,
    ) -> None:
        self.db = db
        self.min_volume_usd = min_volume_usd
        self.enable_data_api_poll = enable_data_api_poll
        self.quiet = quiet
        self.telegram = telegram if telegram is not None else (
            TelegramNotifier.from_env(db) if enable_telegram else None
        )
        self.events = EventDetector(db, self.telegram)
        self._seen: set[str] = set()
        self._stop = threading.Event()

    def _trade_key(self, trade: dict[str, Any]) -> str:
        return (
            f"{trade['transaction_hash']}:"
            f"{trade['proxy_wallet']}:{trade.get('asset_id')}:"
            f"{trade['trade_timestamp']}"
        )

    def _resolve_market_id(self, conn, condition_id: str | None) -> str | None:
        if not condition_id:
            return None
        row = conn.execute(
            "SELECT market_id FROM markets WHERE condition_id = ? LIMIT 1",
            (condition_id,),
        ).fetchone()
        return row["market_id"] if row else None

    def on_trade(self, trade: dict[str, Any]) -> None:
        key = self._trade_key(trade)
        if key in self._seen:
            return
        self._seen.add(key)

        enrich_trade(trade)
        trade_id: int | None = None
        with self.db.session() as conn:
            trade["market_id"] = self._resolve_market_id(conn, trade.get("condition_id"))
            trade_id = self.db.insert_trade(conn, trade)
            if trade_id:
                from poly_intel.wallets.entries import record_wallet_entry

                record_wallet_entry(conn, trade, trade_id=trade_id)

        if trade_id:
            logger.info(
                "TRADE $%.0f | %s %s | %s | %s",
                trade["volume_usd"],
                trade["side"],
                trade.get("outcome") or "",
                trade.get("slug") or trade.get("title") or "?",
                trade["proxy_wallet"][:10] + "…",
            )
            if not self.quiet:
                self._print_trade(trade)
            trade["id"] = trade_id
            self.events.process_trade(trade)
            try:
                from poly_intel.mirror.trading import process_mirror_trade

                process_mirror_trade(self.db, trade)
            except Exception as exc:
                logger.warning("Mirror copy trade failed: %s", exc)
            try:
                from poly_intel.wallets.scoring_ops import refresh_wallet_score

                refresh_wallet_score(self.db, trade["proxy_wallet"])
            except Exception as exc:
                logger.warning("Incremental wallet score failed: %s", exc)

    @staticmethod
    def _print_trade(trade: dict[str, Any]) -> None:
        title = (trade.get("title") or trade.get("slug") or "")[:60]
        prob = trade.get("probability_pct")
        prob_str = f"  @ {prob:.1f}%" if prob is not None else ""
        print(
            f"\n{'=' * 72}\n"
            f"  ${trade['volume_usd']:,.2f}  {trade['side']}  {trade.get('outcome', '')}{prob_str}\n"
            f"  {title}\n"
            f"  wallet: {trade['proxy_wallet']}\n"
            f"  tx:     {trade['transaction_hash']}\n"
            f"{'=' * 72}",
            flush=True,
        )

    def _market_sync_loop(self) -> None:
        while not self._stop.is_set():
            try:
                sync_markets(self.db)
            except Exception as exc:
                logger.exception("Market sync failed: %s", exc)
            self._stop.wait(MARKET_SYNC_INTERVAL_SEC)

    async def run_async(self) -> None:
        self.db.init_schema()

        from poly_intel.alerts.settings import get_alert_settings, get_enabled_event_types

        if self.telegram:
            settings = get_alert_settings(self.db)
            enabled = get_enabled_event_types(self.db)
            logger.info(
                "Telegram alerts on (chat %s) — active signals: %s",
                self.telegram.chat_id,
                ", ".join(enabled) if enabled else "none",
            )
            if not settings.get("telegram_enabled"):
                logger.info("Telegram master switch is OFF in alert settings")
        else:
            logger.info(
                "Telegram disabled — set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID"
            )

        sync_thread = threading.Thread(target=self._market_sync_loop, daemon=True)
        sync_thread.start()

        tasks = [
            asyncio.create_task(
                stream_rtds_trades(self.on_trade, min_volume_usd=self.min_volume_usd)
            )
        ]

        if self.enable_data_api_poll:
            poll_thread = threading.Thread(
                target=poll_data_api_trades,
                args=(self.on_trade,),
                kwargs={
                    "min_volume_usd": self.min_volume_usd,
                    "interval_sec": DATA_API_POLL_INTERVAL_SEC,
                    "seen": self._seen,
                },
                daemon=True,
            )
            poll_thread.start()

        try:
            await asyncio.gather(*tasks)
        finally:
            self._stop.set()

    def run(self) -> None:
        asyncio.run(self.run_async())

    def run_in_background(self) -> threading.Thread:
        """Start monitor in a daemon thread; returns the thread handle."""
        thread = threading.Thread(target=self.run, name="trade-monitor", daemon=True)
        thread.start()
        return thread
