from __future__ import annotations

import sqlite3
from typing import Any, Literal

from poly_intel.db import Database

LeaderboardSort = Literal["volume", "trade_count", "avg_size"]

_SORT_SQL = {
    "volume": "total_volume DESC, trade_count DESC",
    "trade_count": "trade_count DESC, total_volume DESC",
    "avg_size": "avg_trade_size DESC, total_volume DESC",
}


def list_wallet_leaderboard(
    db: Database,
    *,
    order_by: LeaderboardSort = "volume",
    limit: int = 100,
) -> list[sqlite3.Row]:
    order = _SORT_SQL.get(order_by, _SORT_SQL["volume"])
    with db.connect() as conn:
        return conn.execute(
            f"""
            SELECT
                proxy_wallet AS wallet,
                COUNT(*) AS trade_count,
                SUM(volume_usd) AS total_volume,
                COUNT(DISTINCT COALESCE(condition_id, slug, market_id)) AS markets_traded,
                AVG(volume_usd) AS avg_trade_size,
                MAX(trade_timestamp) AS last_seen,
                MAX(trader_name) AS display_name
            FROM trades
            GROUP BY proxy_wallet
            ORDER BY {order}
            LIMIT ?
            """,
            (limit,),
        ).fetchall()


def leaderboard_row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    d = dict(row)
    d["avg_trade_size"] = round(float(d.get("avg_trade_size") or 0), 2)
    d["total_volume"] = round(float(d.get("total_volume") or 0), 2)
    return d
