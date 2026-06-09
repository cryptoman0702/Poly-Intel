from __future__ import annotations

import json
import sqlite3
from typing import Any

from poly_intel.db import Database

# Display metadata for score breakdown (max points for positive components)
BREAKDOWN_META: list[tuple[str, str, float | None, bool]] = [
    ("avg_move", "Avg move after entry", 30.0, False),
    ("entry_win_rate", "Entry win rate", 25.0, False),
    ("depth", "Trade depth", 12.0, False),
    ("sample", "Entry sample", 13.0, False),
    ("consistency", "Consistency", 8.0, False),
    ("profitable_markets", "Profitable markets", 7.0, False),
    ("volume", "Volume percentile", 5.0, False),
    ("lucky_trade_penalty", "Lucky trade penalty", None, True),
    ("low_sample_penalty", "Low sample penalty", None, True),
    ("wash_penalty", "Wash / churn penalty", None, True),
    ("volume_only_penalty", "Volume-only penalty", None, True),
]


def _rows_to_dicts(rows: list[sqlite3.Row]) -> list[dict[str, Any]]:
    return [dict(r) for r in rows]


def list_markets(
    db: Database,
    *,
    status: str | None = "active",
    limit: int = 50,
) -> list[sqlite3.Row]:
    with db.connect() as conn:
        if status:
            return conn.execute(
                """
                SELECT market_id, slug, title, category, volume, liquidity, status, end_date
                FROM markets WHERE status = ?
                ORDER BY volume DESC LIMIT ?
                """,
                (status, limit),
            ).fetchall()
        return conn.execute(
            """
            SELECT market_id, slug, title, category, volume, liquidity, status, end_date
            FROM markets ORDER BY volume DESC LIMIT ?
            """,
            (limit,),
        ).fetchall()


def list_trades(
    db: Database,
    *,
    wallet: str | None = None,
    min_volume: float | None = None,
    limit: int = 50,
) -> list[sqlite3.Row]:
    clauses: list[str] = []
    params: list[Any] = []

    if wallet:
        clauses.append("proxy_wallet = ?")
        params.append(wallet.lower())
    if min_volume is not None:
        clauses.append("volume_usd >= ?")
        params.append(min_volume)

    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    params.append(limit)

    with db.connect() as conn:
        return conn.execute(
            f"""
            SELECT trade_timestamp, volume_usd, side, outcome, slug, title,
                   proxy_wallet, transaction_hash, source, price, probability_pct
            FROM trades {where}
            ORDER BY trade_timestamp DESC LIMIT ?
            """,
            params,
        ).fetchall()


def list_wallets(
    db: Database,
    *,
    min_volume: float | None = None,
    limit: int = 50,
) -> list[sqlite3.Row]:
    having = ""
    params: list[Any] = []
    if min_volume is not None:
        having = "HAVING total_volume >= ?"
        params.append(min_volume)
    params.append(limit)

    with db.connect() as conn:
        return conn.execute(
            f"""
            SELECT
                proxy_wallet AS wallet,
                COUNT(*) AS trade_count,
                SUM(volume_usd) AS total_volume,
                MAX(volume_usd) AS largest_trade,
                MAX(trade_timestamp) AS last_trade_at,
                MAX(trader_name) AS display_name
            FROM trades
            GROUP BY proxy_wallet
            {having}
            ORDER BY total_volume DESC
            LIMIT ?
            """,
            params,
        ).fetchall()


def list_active_wallets(
    db: Database,
    *,
    since_timestamp: int | None = None,
    limit: int = 50,
) -> list[sqlite3.Row]:
    """Wallets with recent large trades, ordered by most recent activity."""
    clauses = ["1=1"]
    params: list[Any] = []
    if since_timestamp is not None:
        clauses.append("trade_timestamp >= ?")
        params.append(since_timestamp)
    where = " AND ".join(clauses)
    params.append(limit)

    with db.connect() as conn:
        return conn.execute(
            f"""
            SELECT
                proxy_wallet AS wallet,
                COUNT(*) AS trade_count,
                SUM(volume_usd) AS total_volume,
                MAX(volume_usd) AS largest_trade,
                MAX(trade_timestamp) AS last_trade_at,
                MAX(trader_name) AS display_name
            FROM trades
            WHERE {where}
            GROUP BY proxy_wallet
            ORDER BY last_trade_at DESC
            LIMIT ?
            """,
            params,
        ).fetchall()


def stats(db: Database) -> dict[str, Any]:
    with db.connect() as conn:
        markets = conn.execute(
            "SELECT status, COUNT(*) AS n FROM markets GROUP BY status"
        ).fetchall()
        trade_stats = conn.execute(
            """
            SELECT COUNT(*) AS trades, COUNT(DISTINCT proxy_wallet) AS wallets,
                   COALESCE(SUM(volume_usd), 0) AS volume
            FROM trades
            """
        ).fetchone()
        active_markets = conn.execute(
            "SELECT COUNT(*) AS n FROM markets WHERE status = 'active'"
        ).fetchone()
    return {
        "markets_by_status": {r["status"]: r["n"] for r in markets},
        "active_markets": active_markets["n"] if active_markets else 0,
        "trades": trade_stats["trades"] if trade_stats else 0,
        "wallets": trade_stats["wallets"] if trade_stats else 0,
        "trade_volume_usd": trade_stats["volume"] if trade_stats else 0,
    }


def list_smart_wallets(
    db: Database,
    *,
    limit: int = 50,
    copyable_only: bool = False,
) -> list[sqlite3.Row]:
    where = "WHERE ws.is_copyable = 1" if copyable_only else ""
    with db.connect() as conn:
        return conn.execute(
            f"""
            SELECT
                   ws.wallet, ws.score, ws.trade_count, ws.market_count, ws.round_trip_markets,
                   ws.win_rate_raw, ws.win_rate_adjusted, ws.estimated_pnl_usd, ws.total_volume_usd,
                   ws.largest_trade_usd, ws.avg_trade_size, ws.avg_move_pct, ws.entry_win_rate,
                   ws.sample_size, ws.is_copyable, ws.top_category, ws.last_trade_at, ws.display_name,
                   ws.flags_json,
                   CASE
                       WHEN t.first_trade_ts IS NULL OR t.last_trade_ts <= t.first_trade_ts THEN ws.trade_count
                       ELSE ROUND((ws.trade_count * 86400.0) / (t.last_trade_ts - t.first_trade_ts), 2)
                   END AS trades_per_day,
                   b.trade_hour_start_utc,
                   b.trade_hour_end_utc
            FROM wallet_scores ws
            LEFT JOIN (
                SELECT
                    proxy_wallet AS wallet,
                    MIN(trade_timestamp) AS first_trade_ts,
                    MAX(trade_timestamp) AS last_trade_ts
                FROM trades
                GROUP BY proxy_wallet
            ) t ON t.wallet = ws.wallet
            LEFT JOIN (
                WITH hourly AS (
                    SELECT
                        proxy_wallet AS wallet,
                        CAST(strftime('%H', datetime(trade_timestamp, 'unixepoch')) AS INTEGER) AS hour_utc,
                        COUNT(*) AS trade_count
                    FROM trades
                    GROUP BY proxy_wallet, hour_utc
                ),
                windowed AS (
                    SELECT
                        h1.wallet,
                        h1.hour_utc AS start_hour,
                        (
                            SELECT COALESCE(SUM(h2.trade_count), 0)
                            FROM hourly h2
                            WHERE h2.wallet = h1.wallet
                              AND (
                                  CASE
                                      WHEN h1.hour_utc + 3 <= 23
                                          THEN h2.hour_utc BETWEEN h1.hour_utc AND h1.hour_utc + 3
                                      ELSE h2.hour_utc >= h1.hour_utc OR h2.hour_utc <= (h1.hour_utc + 3) % 24
                                  END
                              )
                        ) AS window_trades
                    FROM hourly h1
                ),
                best AS (
                    SELECT
                        wallet,
                        start_hour,
                        (start_hour + 4) % 24 AS end_hour,
                        window_trades,
                        ROW_NUMBER() OVER (
                            PARTITION BY wallet
                            ORDER BY window_trades DESC, start_hour ASC
                        ) AS rn
                    FROM windowed
                )
                SELECT
                    wallet,
                    start_hour AS trade_hour_start_utc,
                    end_hour AS trade_hour_end_utc
                FROM best
                WHERE rn = 1
            ) b ON b.wallet = ws.wallet
            {where}
            ORDER BY ws.is_copyable DESC, ws.score DESC, ws.trade_count DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()


def list_wallet_leaderboard(
    db: Database,
    *,
    order_by: str = "volume",
    limit: int = 100,
) -> list[sqlite3.Row]:
    from poly_intel.wallets.leaderboard import list_wallet_leaderboard as _lb

    return _lb(db, order_by=order_by, limit=limit)  # type: ignore[arg-type]


def ensure_wallet_scores(db: Database, *, force: bool = False) -> None:
    """Full recompute when data changed, throttled to avoid blocking the UI."""
    import logging

    from poly_intel.wallets.scoring import recompute_and_store
    from poly_intel.wallets.scoring_ops import should_run_full_recompute

    db.init_schema()
    if not should_run_full_recompute(db, force=force):
        return
    logging.getLogger(__name__).info(
        "Running full wallet score recompute (throttle elapsed or --force)"
    )
    recompute_and_store(db)


def list_wallet_markets(
    db: Database,
    wallet: str,
    *,
    limit: int = 50,
) -> list[sqlite3.Row]:
    with db.connect() as conn:
        return conn.execute(
            """
            SELECT
                COALESCE(MAX(slug), MAX(condition_id), 'unknown') AS slug,
                MAX(title) AS title,
                COUNT(*) AS trade_count,
                SUM(volume_usd) AS total_volume,
                MAX(trade_timestamp) AS last_trade_at,
                SUM(CASE WHEN UPPER(side) = 'BUY' THEN 1 ELSE 0 END) AS buy_count,
                SUM(CASE WHEN UPPER(side) = 'SELL' THEN 1 ELSE 0 END) AS sell_count
            FROM trades
            WHERE proxy_wallet = ?
            GROUP BY LOWER(COALESCE(condition_id, slug, market_id, 'unknown'))
            ORDER BY total_volume DESC
            LIMIT ?
            """,
            (wallet.lower(), limit),
        ).fetchall()


def _parse_breakdown_items(breakdown_json: str | None) -> list[dict[str, Any]]:
    try:
        raw = json.loads(breakdown_json or "{}")
    except json.JSONDecodeError:
        raw = {}
    items: list[dict[str, Any]] = []
    for key, label, max_pts, is_penalty in BREAKDOWN_META:
        val = float(raw.get(key) or 0)
        if val <= 0 and not is_penalty:
            continue
        if val <= 0 and is_penalty:
            continue
        items.append(
            {
                "key": key,
                "label": label,
                "points": round(val, 2),
                "max_points": max_pts,
                "is_penalty": is_penalty,
            }
        )
    return items


def wallet_detail(
    db: Database,
    wallet: str,
    *,
    trades_limit: int = 40,
    markets_limit: int = 40,
) -> dict[str, Any] | None:
    """Full wallet profile for the detail page."""
    from poly_intel.wallets.entries import wallet_entry_stats

    address = wallet.lower().strip()
    if not address:
        return None

    db.init_schema()
    with db.connect() as conn:
        exists = conn.execute(
            "SELECT 1 FROM trades WHERE proxy_wallet = ? LIMIT 1",
            (address,),
        ).fetchone()
        if not exists:
            return None

    with db.connect() as conn:
        score = conn.execute(
            """
            SELECT wallet, score, trade_count, market_count, round_trip_markets,
                   win_rate_raw, win_rate_adjusted, estimated_pnl_usd, total_volume_usd,
                   largest_trade_usd, avg_trade_size, avg_move_pct, entry_win_rate,
                   sample_size, is_copyable, top_category, last_trade_at, display_name,
                   breakdown_json, flags_json, updated_at
            FROM wallet_scores WHERE wallet = ?
            """,
            (address,),
        ).fetchone()

    if score is None:
        from poly_intel.wallets.scoring_ops import refresh_wallet_score

        refresh_wallet_score(db, address)
        with db.connect() as conn:
            score = conn.execute(
                """
                SELECT wallet, score, trade_count, market_count, round_trip_markets,
                       win_rate_raw, win_rate_adjusted, estimated_pnl_usd, total_volume_usd,
                       largest_trade_usd, avg_trade_size, avg_move_pct, entry_win_rate,
                       sample_size, is_copyable, top_category, last_trade_at, display_name,
                       breakdown_json, flags_json, updated_at
                FROM wallet_scores WHERE wallet = ?
                """,
                (address,),
            ).fetchone()

    entry_stats = wallet_entry_stats(db, address)
    recent_trades = _rows_to_dicts(list_trades(db, wallet=address, limit=trades_limit))
    markets = _rows_to_dicts(list_wallet_markets(db, address, limit=markets_limit))

    if score:
        profile = dict(score)
        flags = json.loads(profile.pop("flags_json") or "[]")
        breakdown_json = profile.pop("breakdown_json", "{}")
        profile.pop("updated_at", None)
        profile["is_copyable"] = bool(profile.get("is_copyable"))
    else:
        with db.connect() as conn:
            row = conn.execute(
                """
                SELECT
                    proxy_wallet AS wallet,
                    COUNT(*) AS trade_count,
                    SUM(volume_usd) AS total_volume_usd,
                    MAX(volume_usd) AS largest_trade_usd,
                    AVG(volume_usd) AS avg_trade_size,
                    MAX(trade_timestamp) AS last_trade_at,
                    MAX(trader_name) AS display_name,
                    COUNT(DISTINCT COALESCE(condition_id, slug, market_id)) AS market_count
                FROM trades WHERE proxy_wallet = ?
                GROUP BY proxy_wallet
                """,
                (address,),
            ).fetchone()
        profile = dict(row) if row else {"wallet": address}
        profile.setdefault("score", None)
        profile.setdefault("avg_move_pct", entry_stats.get("avg_move_pct"))
        profile.setdefault("entry_win_rate", entry_stats.get("entry_win_rate"))
        profile.setdefault("sample_size", entry_stats.get("sample_size", 0))
        profile.setdefault("is_copyable", False)
        flags = []
        breakdown_json = "{}"

    breakdown_items = _parse_breakdown_items(breakdown_json)
    try:
        breakdown_raw = json.loads(breakdown_json or "{}")
    except json.JSONDecodeError:
        breakdown_raw = {}

    raw_positive = sum(
        float(breakdown_raw.get(k) or 0)
        for k, _, _, pen in BREAKDOWN_META
        if not pen
    )
    raw_penalty = sum(
        float(breakdown_raw.get(k) or 0)
        for k, _, _, pen in BREAKDOWN_META
        if pen
    )

    return {
        "wallet": address,
        "profile": profile,
        "metrics": {
            "score": profile.get("score"),
            "avg_move_pct": profile.get("avg_move_pct") or entry_stats.get("avg_move_pct"),
            "entry_win_rate": profile.get("entry_win_rate") or entry_stats.get("entry_win_rate"),
            "sample_size": profile.get("sample_size") or entry_stats.get("sample_size", 0),
            "entry_count": entry_stats.get("entry_count", 0),
            "trade_count": profile.get("trade_count"),
            "market_count": profile.get("market_count"),
            "total_volume_usd": profile.get("total_volume_usd"),
            "is_copyable": profile.get("is_copyable", False),
            "top_category": profile.get("top_category"),
        },
        "breakdown": breakdown_items,
        "breakdown_totals": {
            "positive": round(raw_positive, 2),
            "penalty": round(raw_penalty, 2),
            "raw": round(max(0.0, raw_positive - raw_penalty), 2),
        },
        "flags": flags if isinstance(flags, list) else [],
        "recent_trades": recent_trades,
        "markets": markets,
        "polymarket_url": f"https://polymarket.com/profile/{address}",
    }


def list_events(db: Database, *, limit: int = 50) -> list[sqlite3.Row]:
    with db.connect() as conn:
        return conn.execute(
            """
            SELECT event_type, headline, detail, slug, wallet, created_ts
            FROM detected_events
            ORDER BY created_ts DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()


def enrich_events(db: Database, events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    from poly_intel.alerts.market_context import market_context_for_alert

    out: list[dict[str, Any]] = []
    for event in events:
        ctx = market_context_for_alert(db, slug=event.get("slug"))
        out.append({**event, **ctx})
    return out


def overview_payload(db: Database, *, wallet_limit: int = 25) -> dict[str, Any]:
    """Aggregated analytics for Overview tab."""
    db.init_schema()
    with db.connect() as conn:
        wallet_copy_stats = _rows_to_dicts(
            conn.execute(
                """
                SELECT
                    l.follow_wallet AS wallet,
                    COALESCE(ws.display_name, '') AS display_name,
                    COALESCE(ws.score, 0) AS score,
                    COALESCE(ws.top_category, 'Unknown') AS top_category,
                    COUNT(*) AS alerts,
                    ROUND(AVG(CASE WHEN l.pnl_1h > 0 THEN 1.0 ELSE 0.0 END), 4) AS win_rate,
                    ROUND(AVG((l.pnl_1h / NULLIF(l.volume_usd, 0)) * 100.0), 3) AS avg_return_pct,
                    ROUND(SUM(l.pnl_1h), 2) AS total_pnl_usd
                FROM mirror_ledger l
                LEFT JOIN wallet_scores ws ON ws.wallet = l.follow_wallet
                WHERE l.side = 'BUY' AND l.pnl_1h IS NOT NULL
                GROUP BY l.follow_wallet
                HAVING COUNT(*) >= 1
                ORDER BY total_pnl_usd DESC
                LIMIT ?
                """,
                (wallet_limit,),
            ).fetchall()
        )

        score_validation = _rows_to_dicts(
            conn.execute(
                """
                WITH scored AS (
                    SELECT
                        ws.score AS score,
                        (l.pnl_1h / NULLIF(l.volume_usd, 0)) * 100.0 AS return_pct
                    FROM mirror_ledger l
                    INNER JOIN wallet_scores ws ON ws.wallet = l.follow_wallet
                    WHERE l.side = 'BUY' AND l.pnl_1h IS NOT NULL AND ws.score IS NOT NULL
                )
                SELECT
                    CASE
                        WHEN score > 100 THEN '100+'
                        WHEN score >= 95 THEN '95-100'
                        WHEN score >= 90 THEN '90-95'
                        WHEN score >= 85 THEN '85-90'
                        WHEN score >= 80 THEN '80-85'
                        WHEN score >= 75 THEN '75-80'
                        ELSE 'below-75'
                    END AS score_range,
                    ROUND(AVG(return_pct), 3) AS avg_return_pct,
                    COUNT(*) AS trades
                FROM scored
                GROUP BY score_range
                ORDER BY
                    CASE score_range
                        WHEN '100+' THEN 1
                        WHEN '95-100' THEN 2
                        WHEN '90-95' THEN 3
                        WHEN '85-90' THEN 4
                        WHEN '80-85' THEN 5
                        WHEN '75-80' THEN 6
                        ELSE 7
                    END
                """
            ).fetchall()
        )

        category_analysis = _rows_to_dicts(
            conn.execute(
                """
                WITH wallet_perf AS (
                    SELECT
                        l.follow_wallet AS wallet,
                        COALESCE(ws.top_category, 'Unknown') AS focus_category,
                        COUNT(*) AS alerts,
                        ROUND(SUM(l.pnl_1h), 2) AS total_pnl_usd,
                        ROUND(AVG(CASE WHEN l.pnl_1h > 0 THEN 1.0 ELSE 0.0 END), 4) AS win_rate,
                        ROUND(AVG((l.pnl_1h / NULLIF(l.volume_usd, 0)) * 100.0), 3) AS avg_return_pct
                    FROM mirror_ledger l
                    LEFT JOIN wallet_scores ws ON ws.wallet = l.follow_wallet
                    WHERE l.side = 'BUY' AND l.pnl_1h IS NOT NULL
                    GROUP BY l.follow_wallet
                ),
                normalized AS (
                    SELECT
                        wallet,
                        CASE
                            WHEN LOWER(focus_category) LIKE '%weather%' THEN 'Weather'
                            WHEN LOWER(focus_category) LIKE '%sport%' AND LOWER(focus_category) NOT LIKE '%esport%' THEN 'Sports'
                            WHEN LOWER(focus_category) LIKE '%esport%' THEN 'Esports'
                            WHEN LOWER(focus_category) LIKE '%politic%' OR LOWER(focus_category) LIKE '%election%' THEN 'Politics'
                            WHEN LOWER(focus_category) LIKE '%up%' OR LOWER(focus_category) LIKE '%down%' THEN 'Up/Down'
                            ELSE 'Up/Down'
                        END AS category,
                        alerts,
                        total_pnl_usd,
                        win_rate,
                        avg_return_pct
                    FROM wallet_perf
                )
                SELECT
                    category,
                    COUNT(*) AS wallets,
                    SUM(alerts) AS alerts,
                    ROUND(SUM(total_pnl_usd), 2) AS pnl_usd,
                    ROUND(AVG(win_rate), 4) AS win_rate,
                    ROUND(AVG(avg_return_pct), 3) AS avg_return_pct
                FROM normalized
                GROUP BY category
                ORDER BY avg_return_pct DESC
                """
            ).fetchall()
        )

        holding_period = _rows_to_dicts(
            conn.execute(
                """
                WITH base AS (
                    SELECT volume_usd, pnl_15m, pnl_30m, pnl_1h
                    FROM mirror_ledger
                    WHERE side = 'BUY'
                ),
                unioned AS (
                    SELECT '15m' AS period, pnl_15m AS pnl, volume_usd FROM base WHERE pnl_15m IS NOT NULL
                    UNION ALL
                    SELECT '30m' AS period, pnl_30m AS pnl, volume_usd FROM base WHERE pnl_30m IS NOT NULL
                    UNION ALL
                    SELECT '1h' AS period, pnl_1h AS pnl, volume_usd FROM base WHERE pnl_1h IS NOT NULL
                )
                SELECT
                    period,
                    COUNT(*) AS trades,
                    ROUND(AVG(pnl), 3) AS avg_pnl_usd,
                    ROUND(AVG(CASE WHEN pnl > 0 THEN 1.0 ELSE 0.0 END), 4) AS win_rate,
                    ROUND(AVG((pnl / NULLIF(volume_usd, 0)) * 100.0), 3) AS avg_return_pct
                FROM unioned
                GROUP BY period
                ORDER BY CASE period WHEN '15m' THEN 1 WHEN '30m' THEN 2 WHEN '1h' THEN 3 ELSE 4 END
                """
            ).fetchall()
        )

        consensus_strength = _rows_to_dicts(
            conn.execute(
                """
                WITH buys AS (
                    SELECT
                        l.id,
                        l.slug,
                        l.trade_ts,
                        l.pnl_1h,
                        l.volume_usd,
                        CASE WHEN EXISTS (
                            SELECT 1
                            FROM detected_events e
                            WHERE e.event_type = 'smart_cluster_entry'
                              AND LOWER(COALESCE(e.slug, '')) = LOWER(COALESCE(l.slug, ''))
                              AND ABS(e.created_ts - l.trade_ts) <= 1800
                        ) THEN 1 ELSE 0 END AS is_consensus
                    FROM mirror_ledger l
                    WHERE l.side = 'BUY' AND l.pnl_1h IS NOT NULL
                )
                SELECT
                    CASE WHEN is_consensus = 1 THEN 'Consensus' ELSE 'Single wallet' END AS signal_type,
                    COUNT(*) AS trades,
                    ROUND(AVG(CASE WHEN pnl_1h > 0 THEN 1.0 ELSE 0.0 END), 4) AS win_rate,
                    ROUND(AVG((pnl_1h / NULLIF(volume_usd, 0)) * 100.0), 3) AS avg_return_pct,
                    ROUND(SUM(pnl_1h), 2) AS total_pnl_usd
                FROM buys
                GROUP BY is_consensus
                ORDER BY is_consensus DESC
                """
            ).fetchall()
        )

    return {
        "wallet_copy_stats": wallet_copy_stats,
        "score_validation": score_validation,
        "category_analysis": category_analysis,
        "holding_period": holding_period,
        "consensus_strength": consensus_strength,
    }


def dashboard_payload(db: Database) -> dict[str, Any]:
    from poly_intel.analytics.edge_discovery import build_edge_discovery_payload
    from poly_intel.config import PROFITABLE_SCORE_MIN
    from poly_intel.mirror.trading import list_mirror_ledger, mirror_summary, mirror_wallet_stats

    # Keep dashboard payload read-heavy to avoid SQLite write-lock stalls while monitor is running.
    mirror_wallets = mirror_wallet_stats(db, refresh_marks=False, refresh_horizons=False)
    overview = overview_payload(db)
    edge_discovery = build_edge_discovery_payload(db)
    mirror_summary_data = mirror_summary(db)
    holding_vals = [
        float(w["avg_holding_minutes"])
        for w in mirror_wallets
        if w.get("avg_holding_minutes") is not None
    ]
    return {
        "profitable_score_min": PROFITABLE_SCORE_MIN,
        "mirror_wallets": mirror_wallets,
        "mirror_ledger": list_mirror_ledger(db, limit=40),
        "mirror_summary": {
            **mirror_summary_data,
            "avg_holding_minutes": round(sum(holding_vals) / len(holding_vals), 1)
            if holding_vals
            else None,
        },
        "overview": overview,
        "edge_discovery": edge_discovery,
        "smart_wallets": _rows_to_dicts(list_smart_wallets(db, limit=200)),
        "events": enrich_events(db, _rows_to_dicts(list_events(db, limit=40))),
        "alert_settings": _alert_settings_payload(db),
    }


def _alert_settings_payload(db: Database) -> dict[str, Any]:
    from poly_intel.alerts.settings import settings_for_api

    return settings_for_api(db)
