from __future__ import annotations

import json
import logging
import time
from typing import TYPE_CHECKING, Any

from poly_intel.alerts.models import AlertEvent
from poly_intel.alerts.settings import get_active_detector_types, get_enabled_event_types

if TYPE_CHECKING:
    from poly_intel.alerts.telegram import TelegramNotifier
from poly_intel.config import (
    CLUSTER_MIN_WALLETS,
    CLUSTER_WINDOW_SEC,
    POSITION_BUILD_MIN_BUYS,
    POSITION_BUILD_WINDOW_SEC,
    PROFITABLE_SCORE_MIN,
    SPREAD_TIGHTEN_RATIO,
    WHALE_MIN_USD,
)
from poly_intel.db import Database, utc_now_iso
logger = logging.getLogger(__name__)


class EventDetector:
    """Detect high-signal market events and send Telegram alerts (not raw trades)."""

    def __init__(
        self,
        db: Database,
        telegram: TelegramNotifier | None,  # noqa: F821
    ) -> None:
        self.db = db
        self.telegram = telegram

    def _detectors(self) -> dict[str, Any]:
        return {
            "whale_buy": self._detect_whale_buy,
            "smart_wallet_buy": self._detect_smart_wallet_buy,
            "smart_cluster_entry": self._detect_smart_cluster_entry,
            "position_building": self._detect_position_building,
            "spread_tightened": self._detect_spread_tightened,
        }

    def process_trade(self, trade: dict[str, Any]) -> list[AlertEvent]:
        """Run enabled detectors for a newly stored trade; return fired events."""
        enabled_types = get_active_detector_types(self.db)
        detectors = self._detectors()
        events: list[AlertEvent] = []
        for event_type in enabled_types:
            detector = detectors.get(event_type)
            if not detector:
                continue
            try:
                ev = detector(trade)
                if ev:
                    events.extend(ev if isinstance(ev, list) else [ev])
            except Exception as exc:
                logger.exception("Event detector %s failed: %s", event_type, exc)

        for ev in events:
            self._persist_event(ev)
            self._mirror_on_event(ev)
            if self._should_send_telegram(ev):
                self._notify_telegram(ev)
        return events

    def _market_key(self, trade: dict[str, Any]) -> str:
        return (trade.get("condition_id") or trade.get("slug") or "unknown").lower()

    def _wallet_score_row(self, conn, wallet: str) -> Any:
        return conn.execute(
            """
            SELECT score, is_copyable, sample_size, avg_move_pct, entry_win_rate, trade_count
            FROM wallet_scores WHERE wallet = ?
            """,
            (wallet.lower(),),
        ).fetchone()

    def _should_send_telegram(self, event: AlertEvent) -> bool:
        if not self.telegram:
            return False
        from poly_intel.alerts.settings import is_telegram_alerts_enabled

        if not is_telegram_alerts_enabled(self.db):
            return False
        return event.event_type in get_enabled_event_types(self.db)

    def _persist_event(self, event: AlertEvent) -> None:
        with self.db.session() as conn:
            conn.execute(
                """
                INSERT INTO detected_events (
                    event_type, dedup_key, slug, wallet, headline, detail, payload_json, created_ts
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event.event_type,
                    event.dedup_key,
                    event.slug,
                    event.wallet,
                    event.headline,
                    event.detail,
                    json.dumps(event.extra or {}),
                    int(time.time()),
                ),
            )
        logger.info("ALERT %s: %s", event.event_type, event.headline)

    def _mirror_on_event(self, event: AlertEvent) -> None:
        if event.event_type == "smart_wallet_buy" and event.wallet and event.trade:
            try:
                from poly_intel.mirror.trading import (
                    activate_mirror_on_signal,
                    process_mirror_trade,
                )

                score = (event.extra or {}).get("score")
                activate_mirror_on_signal(
                    self.db, event.wallet, score=float(score) if score else None
                )
                process_mirror_trade(self.db, event.trade)
            except Exception as exc:
                logger.warning("Mirror copy on signal failed: %s", exc)
        elif event.event_type == "smart_cluster_entry" and event.trade:
            try:
                from poly_intel.mirror.trading import mirror_cluster_entry

                trade = event.trade
                extra = event.extra or {}
                wallets = extra.get("wallets") or []
                scores = extra.get("scores") or {}
                outcome = (trade.get("outcome") or "").strip()
                if not wallets or not outcome:
                    return
                mirror_cluster_entry(
                    self.db,
                    wallets=wallets,
                    scores=scores,
                    condition_id=trade.get("condition_id"),
                    slug=trade.get("slug"),
                    outcome=outcome,
                    since_ts=int(time.time()) - CLUSTER_WINDOW_SEC,
                )
            except Exception as exc:
                logger.warning("Mirror cluster copy failed: %s", exc)

    def _notify_telegram(self, event: AlertEvent) -> None:
        if self.telegram:
            self.telegram.notify_event(event)

    def _detect_whale_buy(self, trade: dict[str, Any]) -> AlertEvent | None:
        if trade.get("side") != "BUY":
            return None
        vol = float(trade.get("volume_usd") or 0)
        if vol < WHALE_MIN_USD:
            return None
        outcome = trade.get("outcome") or "outcome"
        mk = self._market_key(trade)
        return AlertEvent(
            event_type="whale_buy",
            headline=f"Whale bought ${vol:,.0f}+",
            detail=f"Large BUY on {outcome} at {trade.get('probability_pct', trade.get('price', 0) * 100):.1f}%",
            dedup_key=f"whale_buy:{mk}:{int(vol // 1000)}",
            slug=trade.get("slug"),
            wallet=trade.get("proxy_wallet"),
            trade=trade,
            extra={"volume_usd": vol},
        )

    def _detect_smart_wallet_buy(self, trade: dict[str, Any]) -> AlertEvent | None:
        if trade.get("side") != "BUY":
            return None
        wallet = (trade.get("proxy_wallet") or "").lower()
        with self.db.connect() as conn:
            row = self._wallet_score_row(conn, wallet)
        if not row:
            try:
                from poly_intel.wallets.scoring_ops import refresh_wallet_score

                refresh_wallet_score(self.db, wallet)
            except Exception:
                pass
            with self.db.connect() as conn:
                row = self._wallet_score_row(conn, wallet)
        if not row:
            return None
        score = float(row["score"])
        is_copyable = bool(row["is_copyable"])
        sample_size = int(row["sample_size"] or 0)
        avg_move = row["avg_move_pct"]
        if score <= PROFITABLE_SCORE_MIN:
            return None
        outcome = (trade.get("outcome") or "YES").upper()
        if outcome not in ("YES", "NO"):
            outcome = trade.get("outcome") or "outcome"
        return AlertEvent(
            event_type="smart_wallet_buy",
            headline=f"Smart wallet bought {outcome}",
            detail=f"Score {score:.0f} · ${float(trade['volume_usd']):,.0f} BUY",
            dedup_key=f"smart_buy:{wallet}:{self._market_key(trade)}",
            slug=trade.get("slug"),
            wallet=wallet,
            trade=trade,
            extra={
                "score": round(score, 0),
                "avg_move_pct": avg_move,
                "entry_win_rate": row["entry_win_rate"],
                "is_copyable": is_copyable,
                "volume_usd": float(trade.get("volume_usd") or 0),
            },
        )

    def _detect_smart_cluster_entry(self, trade: dict[str, Any]) -> AlertEvent | None:
        if trade.get("side") != "BUY":
            return None
        from poly_intel.analytics.market_category import is_crypto_updown_5m_market

        if is_crypto_updown_5m_market(
            slug=trade.get("slug"), title=trade.get("title")
        ):
            return None
        since = int(time.time()) - CLUSTER_WINDOW_SEC
        cond = (trade.get("condition_id") or "").lower()
        slug = (trade.get("slug") or "").lower()
        outcome = (trade.get("outcome") or "").strip().lower()
        if cond:
            market_clause = "LOWER(t.condition_id) = ?"
            market_arg = cond
        elif slug:
            market_clause = "LOWER(t.slug) = ?"
            market_arg = slug
        else:
            return None
        if not outcome:
            return None
        with self.db.connect() as conn:
            rows = conn.execute(
                f"""
                SELECT t.proxy_wallet AS wallet, ws.score, t.volume_usd, t.price,
                       t.probability_pct, t.trade_timestamp, t.side, t.outcome, t.title
                FROM trades t
                INNER JOIN wallet_scores ws ON ws.wallet = t.proxy_wallet
                WHERE t.side = 'BUY'
                  AND t.trade_timestamp >= ?
                  AND {market_clause}
                  AND LOWER(COALESCE(t.outcome, '')) = ?
                  AND ws.score >= ?
                ORDER BY t.trade_timestamp DESC
                """,
                (since, market_arg, outcome, PROFITABLE_SCORE_MIN),
            ).fetchall()
        by_wallet: dict[str, dict[str, Any]] = {}
        for row in rows:
            wallet = row["wallet"].lower()
            if wallet in by_wallet:
                continue
            prob = row["probability_pct"]
            price = float(row["price"] or 0)
            if prob is None and price > 0:
                prob = price * 100.0
            by_wallet[wallet] = {
                "wallet": wallet,
                "score": float(row["score"]),
                "volume_usd": float(row["volume_usd"] or 0),
                "price": price,
                "probability_pct": float(prob) if prob is not None else None,
                "trade_timestamp": int(row["trade_timestamp"]),
                "side": row["side"],
                "outcome": row["outcome"] or trade.get("outcome"),
            }
        wallet_entries = sorted(by_wallet.values(), key=lambda w: w["score"], reverse=True)
        if len(wallet_entries) < CLUSTER_MIN_WALLETS:
            return None
        wallet_list = [w["wallet"] for w in wallet_entries]
        scores = {w["wallet"]: w["score"] for w in wallet_entries}
        total_vol = sum(w["volume_usd"] for w in wallet_entries)
        probs = [w["probability_pct"] for w in wallet_entries if w["probability_pct"] is not None]
        avg_prob = sum(probs) / len(probs) if probs else None
        outcome_label = wallet_entries[0].get("outcome") or trade.get("outcome") or "—"
        wallets_preview = ", ".join(w["wallet"][:10] for w in wallet_entries[:5])
        if len(wallet_entries) > 5:
            wallets_preview += "…"
        return AlertEvent(
            event_type="smart_cluster_entry",
            headline=f"{len(wallet_entries)} smart wallets entered same market",
            detail=f"BUY {outcome_label}: {wallets_preview}",
            dedup_key=f"cluster:{cond or slug}",
            slug=trade.get("slug"),
            wallet=(trade.get("proxy_wallet") or "").lower() or None,
            trade=trade,
            extra={
                "wallet_count": len(wallet_entries),
                "wallets": wallet_list,
                "scores": scores,
                "wallet_entries": wallet_entries,
                "cluster": {
                    "side": "BUY",
                    "outcome": outcome_label,
                    "total_volume_usd": round(total_vol, 2),
                    "avg_probability_pct": round(avg_prob, 1) if avg_prob is not None else None,
                },
            },
        )

    def _detect_position_building(self, trade: dict[str, Any]) -> AlertEvent | None:
        if trade.get("side") != "BUY":
            return None
        wallet = (trade.get("proxy_wallet") or "").lower()
        cond = (trade.get("condition_id") or "").lower()
        slug = (trade.get("slug") or "").lower()
        if cond:
            market_clause = "LOWER(condition_id) = ?"
            market_arg = cond
        elif slug:
            market_clause = "LOWER(slug) = ?"
            market_arg = slug
        else:
            return None
        since = int(time.time()) - POSITION_BUILD_WINDOW_SEC
        with self.db.connect() as conn:
            rows = conn.execute(
                f"""
                SELECT side, volume_usd, trade_timestamp
                FROM trades
                WHERE proxy_wallet = ?
                  AND trade_timestamp >= ?
                  AND {market_clause}
                ORDER BY trade_timestamp ASC
                """,
                (wallet, since, market_arg),
            ).fetchall()
        buys = [r for r in rows if r["side"] == "BUY"]
        sells = [r for r in rows if r["side"] == "SELL"]
        if len(buys) < POSITION_BUILD_MIN_BUYS:
            return None
        buy_vol = sum(r["volume_usd"] for r in buys)
        sell_vol = sum(r["volume_usd"] for r in sells)
        if sell_vol > buy_vol * 0.35:
            return None
        # Slow build: buys span at least 2 hours
        span = buys[-1]["trade_timestamp"] - buys[0]["trade_timestamp"]
        if span < 7200:
            return None
        return AlertEvent(
            event_type="position_building",
            headline="Wallet building position slowly",
            detail=f"{len(buys)} BUYs · ${buy_vol:,.0f} in · ${sell_vol:,.0f} out over {span // 3600}h+",
            dedup_key=f"build:{wallet}:{cond or slug}",
            slug=trade.get("slug"),
            wallet=wallet,
            trade=trade,
            extra={"buy_count": len(buys), "buy_vol": buy_vol},
        )

    def _detect_spread_tightened(self, trade: dict[str, Any]) -> AlertEvent | None:
        """Proxy: recent price range collapsed vs prior 24h (book tightening signal)."""
        slug = trade.get("slug")
        if not slug:
            return None
        now = int(time.time())
        with self.db.connect() as conn:
            prices_1h = [
                r["price"]
                for r in conn.execute(
                    """
                    SELECT price FROM trades
                    WHERE slug = ? AND trade_timestamp >= ? AND price > 0 AND price <= 1
                    """,
                    (slug, now - 3600),
                ).fetchall()
            ]
            prices_24h = [
                r["price"]
                for r in conn.execute(
                    """
                    SELECT price FROM trades
                    WHERE slug = ? AND trade_timestamp >= ? AND price > 0 AND price <= 1
                    """,
                    (slug, now - 86400),
                ).fetchall()
            ]
        if len(prices_1h) < 3 or len(prices_24h) < 8:
            return None
        range_1h = max(prices_1h) - min(prices_1h)
        range_24h = max(prices_24h) - min(prices_24h)
        if range_24h <= 0.02:
            return None
        if range_1h > range_24h * SPREAD_TIGHTEN_RATIO:
            return None
        return AlertEvent(
            event_type="spread_tightened",
            headline="Spread tightened suddenly",
            detail=f"1h range {range_1h:.1%} vs 24h {range_24h:.1%} (prices converging)",
            dedup_key=f"spread:{slug.lower()}",
            slug=slug,
            trade=trade,
            extra={"range_1h": range_1h, "range_24h": range_24h},
        )
