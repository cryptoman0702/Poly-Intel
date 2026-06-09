from __future__ import annotations

import json
import logging
import math
import time
from dataclasses import asdict
from typing import Any

from poly_intel.config import SCORE_RECOMPUTE_MIN_INTERVAL_SEC
from poly_intel.db import Database, utc_now_iso
from poly_intel.wallets.aggregate import load_wallet_trades, slug_price_series_for_slugs
from poly_intel.wallets.entries import batch_wallet_entry_stats, fill_forward_prices
from poly_intel.wallets.scoring import WalletScoreResult, score_wallet

logger = logging.getLogger(__name__)


def _cohort_volume_percentile(db: Database, wallet_volume: float) -> float:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT MAX(total_volume_usd) AS mx FROM wallet_scores"
        ).fetchone()
    mx = float(row["mx"] or 0) if row else 0.0
    denom = max(mx, wallet_volume, 1.0)
    return math.log1p(wallet_volume) / math.log1p(denom)


def upsert_wallet_score(db: Database, result: WalletScoreResult) -> None:
    db.init_schema()
    with db.session() as conn:
        conn.execute(
            """
            INSERT INTO wallet_scores (
                wallet, score, trade_count, market_count, round_trip_markets,
                win_rate_raw, win_rate_adjusted, estimated_pnl_usd, total_volume_usd,
                largest_trade_usd, avg_trade_size, avg_move_pct, entry_win_rate,
                sample_size, is_copyable, top_category, last_trade_at, display_name,
                breakdown_json, flags_json, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(wallet) DO UPDATE SET
                score=excluded.score,
                trade_count=excluded.trade_count,
                market_count=excluded.market_count,
                round_trip_markets=excluded.round_trip_markets,
                win_rate_raw=excluded.win_rate_raw,
                win_rate_adjusted=excluded.win_rate_adjusted,
                estimated_pnl_usd=excluded.estimated_pnl_usd,
                total_volume_usd=excluded.total_volume_usd,
                largest_trade_usd=excluded.largest_trade_usd,
                avg_trade_size=excluded.avg_trade_size,
                avg_move_pct=excluded.avg_move_pct,
                entry_win_rate=excluded.entry_win_rate,
                sample_size=excluded.sample_size,
                is_copyable=excluded.is_copyable,
                top_category=excluded.top_category,
                last_trade_at=excluded.last_trade_at,
                display_name=excluded.display_name,
                breakdown_json=excluded.breakdown_json,
                flags_json=excluded.flags_json,
                updated_at=excluded.updated_at
            """,
            (
                result.wallet,
                result.score,
                result.trade_count,
                result.market_count,
                result.round_trip_markets,
                result.win_rate_raw,
                result.win_rate_adjusted,
                result.estimated_pnl_usd,
                result.total_volume_usd,
                result.largest_trade_usd,
                result.avg_trade_size,
                result.avg_move_pct,
                result.entry_win_rate,
                result.sample_size,
                1 if result.is_copyable else 0,
                result.top_category,
                result.last_trade_at,
                result.display_name,
                json.dumps(asdict(result.breakdown)),
                json.dumps(result.flags),
                utc_now_iso(),
            ),
        )


def refresh_wallet_score(db: Database, wallet: str) -> WalletScoreResult | None:
    """Re-score one wallet after a new trade (fast path)."""
    address = wallet.lower().strip()
    trades = load_wallet_trades(db, address)
    if len(trades) < 2:
        return None

    fill_forward_prices(db, wallet=address)
    entry_stats = batch_wallet_entry_stats(db).get(
        address,
        {
            "entry_count": 0,
            "sample_size": 0,
            "avg_move_pct": None,
            "entry_win_rate": None,
            "move_std": None,
        },
    )
    slugs = {t["slug"] for t in trades if t.get("slug")}
    slug_series = slug_price_series_for_slugs(db, slugs)
    total_vol = sum(float(t.get("volume_usd") or 0) for t in trades)
    percentile = _cohort_volume_percentile(db, total_vol)

    result = score_wallet(address, trades, slug_series, percentile, entry_stats)
    upsert_wallet_score(db, result)
    return result


def should_run_full_recompute(db: Database, *, force: bool = False) -> bool:
    if force:
        return True
    with db.connect() as conn:
        trade_count = conn.execute("SELECT COUNT(*) AS n FROM trades").fetchone()["n"]
        entry_count = conn.execute(
            "SELECT COUNT(*) AS n FROM wallet_entries"
        ).fetchone()["n"]
        stored_trades = db.get_state(conn, "scores_trade_count")
        stored_entries = db.get_state(conn, "scores_entry_count")
        last_ts = db.get_state(conn, "last_wallet_scores_recompute_ts")

    if stored_trades != str(trade_count) or stored_entries != str(entry_count):
        if last_ts:
            try:
                if time.time() - float(last_ts) < SCORE_RECOMPUTE_MIN_INTERVAL_SEC:
                    return False
            except ValueError:
                pass
        return True
    return False


def mark_scores_synced(db: Database) -> None:
    with db.session() as conn:
        trade_count = conn.execute("SELECT COUNT(*) AS n FROM trades").fetchone()["n"]
        entry_count = conn.execute(
            "SELECT COUNT(*) AS n FROM wallet_entries"
        ).fetchone()["n"]
        db.set_state(conn, "scores_trade_count", str(trade_count))
        db.set_state(conn, "scores_entry_count", str(entry_count))
        db.set_state(conn, "last_wallet_scores_recompute_ts", str(time.time()))
