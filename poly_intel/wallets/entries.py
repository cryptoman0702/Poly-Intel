from __future__ import annotations

import time
from collections import defaultdict
from typing import Any

from poly_intel.db import Database, utc_now_iso

HORIZONS_SEC = (3600, 6 * 3600, 24 * 3600)
HORIZON_COLS = ("price_1h", "price_6h", "price_24h")
MOVE_COLS = ("move_1h_pct", "move_6h_pct", "move_24h_pct")
# Match forward price within ±45 minutes of target time
PRICE_TOLERANCE_SEC = 45 * 60


def market_key(trade: dict[str, Any]) -> str:
    return (trade.get("condition_id") or trade.get("slug") or "unknown").lower()


def outcome_key(trade: dict[str, Any]) -> str:
    asset = (trade.get("asset_id") or "").strip().lower()
    if asset:
        return asset
    slug = (trade.get("slug") or "").lower()
    outcome = (trade.get("outcome") or "").lower()
    return f"{slug}:{outcome}" if slug else f"unknown:{outcome}"


def move_after_entry(entry_price: float, later_price: float) -> float:
    """Price change in percentage points (e.g. 0.42 → 0.46 = +4.0)."""
    if entry_price <= 0:
        return 0.0
    return round((later_price - entry_price) * 100.0, 2)


def price_at_horizon(
    series: list[tuple[int, float]],
    entry_ts: int,
    horizon_sec: int,
) -> float | None:
    if not series:
        return None
    target = entry_ts + horizon_sec
    window = [
        (ts, p)
        for ts, p in series
        if ts > entry_ts and abs(ts - target) <= PRICE_TOLERANCE_SEC
    ]
    if window:
        return min(window, key=lambda x: abs(x[0] - target))[1]
    later = [(ts, p) for ts, p in series if entry_ts < ts <= target + PRICE_TOLERANCE_SEC]
    if not later:
        return None
    return min(later, key=lambda x: abs(x[0] - target))[1]


def market_price_at_time(
    db: Database, okey: str, signal_ts: int, *, window_sec: int = 180
) -> float | None:
    """Nearest traded price for an outcome around signal time (mirror entry quote)."""
    key = (okey or "").lower()
    if not key or key == ":":
        return None
    lo = signal_ts - window_sec
    hi = signal_ts + window_sec
    with db.connect() as conn:
        row = conn.execute(
            """
            SELECT price
            FROM trades
            WHERE LOWER(COALESCE(NULLIF(asset_id, ''), slug || ':' || COALESCE(outcome, ''))) = ?
              AND price > 0 AND price <= 1
              AND trade_timestamp BETWEEN ? AND ?
            ORDER BY ABS(trade_timestamp - ?) ASC, trade_timestamp DESC
            LIMIT 1
            """,
            (key, lo, hi, signal_ts),
        ).fetchone()
        if row:
            return float(row["price"])
        row = conn.execute(
            """
            SELECT price
            FROM trades
            WHERE LOWER(COALESCE(NULLIF(asset_id, ''), slug || ':' || COALESCE(outcome, ''))) = ?
              AND price > 0 AND price <= 1
              AND trade_timestamp <= ?
            ORDER BY trade_timestamp DESC
            LIMIT 1
            """,
            (key, signal_ts + window_sec),
        ).fetchone()
    return float(row["price"]) if row else None


def mirror_execution_price(
    db: Database,
    okey: str,
    leader_price: float,
    leader_ts: int,
    received_ts: float,
    delay_sec: float,
    *,
    exclude_trade_id: int | None = None,
) -> tuple[float, int]:
    """
    Price for a copy-bot fill after execution delay (PolyGun-style).
    Uses later market prints when available; otherwise extrapolates short momentum.
    """
    key = (okey or "").lower()
    if not key or key == ":":
        return leader_price, int(received_ts + delay_sec)
    exec_ts = int(received_ts + delay_sec)
    okey_sql = (
        "LOWER(COALESCE(NULLIF(asset_id, ''), slug || ':' || COALESCE(outcome, '')))"
    )
    ex_id = exclude_trade_id if exclude_trade_id is not None else -1

    with db.connect() as conn:
        rows = conn.execute(
            f"""
            SELECT price, trade_timestamp, id
            FROM trades
            WHERE {okey_sql} = ?
              AND price > 0 AND price <= 1
              AND trade_timestamp >= ?
              AND id != ?
            ORDER BY trade_timestamp ASC
            LIMIT 100
            """,
            (key, leader_ts, ex_id),
        ).fetchall()

    if rows:
        best = min(rows, key=lambda r: abs(int(r["trade_timestamp"]) - exec_ts))
        return float(best["price"]), exec_ts

    with db.connect() as conn:
        recent = conn.execute(
            f"""
            SELECT price, trade_timestamp
            FROM trades
            WHERE {okey_sql} = ?
              AND price > 0 AND price <= 1
              AND trade_timestamp BETWEEN ? AND ?
            ORDER BY trade_timestamp ASC
            """,
            (key, leader_ts - 300, leader_ts),
        ).fetchall()

    if len(recent) >= 2:
        p0 = float(recent[-2]["price"])
        t0 = int(recent[-2]["trade_timestamp"])
        p1 = float(recent[-1]["price"])
        t1 = int(recent[-1]["trade_timestamp"])
        drift = (p1 - p0) / max(1, t1 - t0)
        est = leader_price + drift * delay_sec
    elif recent:
        est = float(recent[-1]["price"])
    else:
        est = leader_price

    # No post-leader prints: model PolyGun-style delay slippage (~0.4pp per 5s)
    if not rows:
        drift_pp = 0.4 * (delay_sec / 5.0)
        if leader_price >= 0.55:
            est = leader_price - drift_pp / 100.0
        else:
            est = leader_price + drift_pp / 100.0

    est = max(0.01, min(0.99, round(est, 4)))
    return est, exec_ts


def global_outcome_price_series(db: Database) -> dict[str, list[tuple[int, float]]]:
    with db.connect() as conn:
        rows = conn.execute(
            """
            SELECT
                COALESCE(NULLIF(asset_id, ''), slug || ':' || COALESCE(outcome, '')) AS okey,
                trade_timestamp,
                price
            FROM trades
            WHERE price > 0 AND price <= 1
              AND (asset_id IS NOT NULL AND asset_id != '' OR slug IS NOT NULL AND slug != '')
            ORDER BY okey, trade_timestamp ASC
            """
        ).fetchall()
    return _rows_to_outcome_series(rows)


def outcome_price_series_for_keys(
    db: Database, outcome_keys: set[str]
) -> dict[str, list[tuple[int, float]]]:
    """Load price series only for given outcome keys (incremental path)."""
    keys = {k.lower() for k in outcome_keys if k and k != ":"}
    if not keys:
        return {}
    placeholders = ",".join("?" * len(keys))
    with db.connect() as conn:
        rows = conn.execute(
            f"""
            SELECT
                COALESCE(NULLIF(asset_id, ''), slug || ':' || COALESCE(outcome, '')) AS okey,
                trade_timestamp,
                price
            FROM trades
            WHERE price > 0 AND price <= 1
              AND LOWER(COALESCE(NULLIF(asset_id, ''), slug || ':' || COALESCE(outcome, '')))
                  IN ({placeholders})
            ORDER BY okey, trade_timestamp ASC
            """,
            tuple(keys),
        ).fetchall()
    return _rows_to_outcome_series(rows)


def _rows_to_outcome_series(rows) -> dict[str, list[tuple[int, float]]]:
    series: dict[str, list[tuple[int, float]]] = defaultdict(list)
    for r in rows:
        key = (r["okey"] or "").lower()
        if not key or key == ":":
            continue
        series[key].append((int(r["trade_timestamp"]), float(r["price"])))
    return dict(series)


def record_wallet_entry(
    conn,
    trade: dict[str, Any],
    *,
    trade_id: int | None = None,
) -> bool:
    """Store a BUY entry for forward price tracking."""
    if (trade.get("side") or "").upper() != "BUY":
        return False
    price = float(trade.get("price") or 0)
    if price <= 0 or price > 1:
        return False
    wallet = (trade.get("proxy_wallet") or "").lower()
    if not wallet:
        return False
    ts = int(trade["trade_timestamp"])
    tx = trade.get("transaction_hash")
    mk = market_key(trade)
    ok = outcome_key(trade)
    cur = conn.execute(
        """
        INSERT OR IGNORE INTO wallet_entries (
            trade_id, wallet, market_key, slug, title, outcome, outcome_key,
            side, price_at_entry, time_at_entry, volume_usd, transaction_hash
        ) VALUES (?, ?, ?, ?, ?, ?, ?, 'BUY', ?, ?, ?, ?)
        """,
        (
            trade_id,
            wallet,
            mk,
            trade.get("slug"),
            trade.get("title"),
            trade.get("outcome"),
            ok,
            price,
            ts,
            float(trade.get("volume_usd") or 0),
            tx,
        ),
    )
    return cur.rowcount > 0


def backfill_entries_from_trades(db: Database, *, batch_limit: int | None = None) -> int:
    from poly_intel.config import ENTRY_BACKFILL_BATCH

    if batch_limit is None:
        batch_limit = ENTRY_BACKFILL_BATCH
    """Create wallet_entries for historical BUY trades not yet tracked."""
    db.init_schema()
    added = 0
    with db.session() as conn:
        rows = conn.execute(
            """
            SELECT
                t.id, t.proxy_wallet, t.side, t.price, t.volume_usd,
                t.condition_id, t.slug, t.title, t.outcome, t.asset_id,
                t.trade_timestamp, t.transaction_hash
            FROM trades t
            WHERE UPPER(t.side) = 'BUY' AND t.price > 0 AND t.price <= 1
              AND NOT EXISTS (
                SELECT 1 FROM wallet_entries e
                WHERE e.wallet = LOWER(t.proxy_wallet)
                  AND e.time_at_entry = t.trade_timestamp
                  AND e.market_key = LOWER(COALESCE(t.condition_id, t.slug, 'unknown'))
              )
            ORDER BY t.trade_timestamp ASC
            LIMIT ?
            """,
            (batch_limit,),
        ).fetchall()
        for row in rows:
            trade = dict(row)
            trade["proxy_wallet"] = trade["proxy_wallet"].lower()
            if record_wallet_entry(conn, trade, trade_id=trade["id"]):
                added += 1
    return added


def fill_forward_prices(
    db: Database,
    *,
    wallet: str | None = None,
    batch_limit: int | None = None,
) -> int:
    """Compute price_1h/6h/24h for entries missing forward prices (batched)."""
    from poly_intel.config import ENTRY_FILL_BATCH

    if batch_limit is None:
        batch_limit = ENTRY_FILL_BATCH
    db.init_schema()
    now = int(time.time())
    wallet_clause = "AND wallet = ?" if wallet else ""
    params: list[Any] = [wallet.lower()] if wallet else []

    with db.connect() as conn:
        rows = conn.execute(
            f"""
            SELECT id, outcome_key, price_at_entry, time_at_entry,
                   price_1h, price_6h, price_24h
            FROM wallet_entries
            WHERE side = 'BUY'
              AND (price_24h IS NULL OR price_6h IS NULL OR price_1h IS NULL)
              {wallet_clause}
            ORDER BY time_at_entry ASC
            LIMIT ?
            """,
            (*params, batch_limit),
        ).fetchall()

    if not rows:
        return 0

    keys = {(r["outcome_key"] or "").lower() for r in rows}
    series = outcome_price_series_for_keys(db, keys)
    updated = 0
    with db.session() as conn:
        for row in rows:
            entry_ts = int(row["time_at_entry"])
            entry_price = float(row["price_at_entry"])
            oseries = series.get((row["outcome_key"] or "").lower()) or []
            updates: dict[str, Any] = {}
            for horizon, pcol, mcol in zip(HORIZONS_SEC, HORIZON_COLS, MOVE_COLS):
                if row[pcol] is not None:
                    continue
                if now < entry_ts + horizon:
                    continue
                later = price_at_horizon(oseries, entry_ts, horizon)
                if later is None:
                    continue
                move = move_after_entry(entry_price, later)
                updates[pcol] = later
                updates[mcol] = move
            if not updates:
                continue
            sets = ", ".join(f"{k} = ?" for k in updates)
            conn.execute(
                f"UPDATE wallet_entries SET {sets}, computed_at = ? WHERE id = ?",
                (*updates.values(), utc_now_iso(), row["id"]),
            )
            updated += 1
    return updated


def batch_wallet_entry_stats(db: Database) -> dict[str, dict[str, Any]]:
    """One query for all wallets' entry aggregates (avoids N+1 during full recompute)."""
    with db.connect() as conn:
        rows = conn.execute(
            """
            SELECT
                wallet,
                COUNT(*) AS entry_count,
                SUM(CASE WHEN move_24h_pct IS NOT NULL THEN 1 ELSE 0 END) AS sample_size,
                AVG(
                    CASE
                        WHEN move_24h_pct IS NOT NULL THEN move_24h_pct
                        WHEN move_6h_pct IS NOT NULL THEN move_6h_pct
                        WHEN move_1h_pct IS NOT NULL THEN move_1h_pct * 0.5
                    END
                ) AS avg_move_pct,
                AVG(
                    CASE
                        WHEN move_24h_pct IS NOT NULL AND move_24h_pct > 0 THEN 1.0
                        WHEN move_24h_pct IS NOT NULL THEN 0.0
                        WHEN move_6h_pct IS NOT NULL AND move_6h_pct > 0 THEN 1.0
                        WHEN move_6h_pct IS NOT NULL THEN 0.0
                        WHEN move_1h_pct IS NOT NULL AND move_1h_pct > 0 THEN 1.0
                        WHEN move_1h_pct IS NOT NULL THEN 0.0
                    END
                ) AS entry_win_rate
            FROM wallet_entries
            WHERE side = 'BUY'
            GROUP BY wallet
            """
        ).fetchall()

    return {
        r["wallet"]: {
            "entry_count": int(r["entry_count"] or 0),
            "sample_size": int(r["sample_size"] or 0),
            "avg_move_pct": round(float(r["avg_move_pct"]), 2)
            if r["avg_move_pct"] is not None
            else None,
            "entry_win_rate": round(float(r["entry_win_rate"]), 3)
            if r["entry_win_rate"] is not None
            else None,
            "move_std": None,
        }
        for r in rows
    }


def wallet_entry_stats(db: Database, wallet: str) -> dict[str, Any]:
    """Aggregate forward-move stats for scoring."""
    with db.connect() as conn:
        rows = conn.execute(
            """
            SELECT move_1h_pct, move_6h_pct, move_24h_pct, volume_usd
            FROM wallet_entries
            WHERE wallet = ? AND side = 'BUY'
            """,
            (wallet.lower(),),
        ).fetchall()
    if not rows:
        return {
            "entry_count": 0,
            "sample_size": 0,
            "avg_move_pct": None,
            "entry_win_rate": None,
            "move_std": None,
        }

    moves: list[float] = []
    wins = 0
    sample_24h = 0
    for r in rows:
        m = r["move_24h_pct"]
        if m is not None:
            moves.append(float(m))
            sample_24h += 1
            if m > 0:
                wins += 1
            continue
        m = r["move_6h_pct"]
        if m is not None:
            moves.append(float(m))
            if m > 0:
                wins += 1
            continue
        m = r["move_1h_pct"]
        if m is not None:
            moves.append(float(m) * 0.5)
            if m > 0:
                wins += 1

    if not moves:
        return {
            "entry_count": len(rows),
            "sample_size": 0,
            "avg_move_pct": None,
            "entry_win_rate": None,
            "move_std": None,
        }

    avg = sum(moves) / len(moves)
    wr = wins / len(moves)
    variance = sum((m - avg) ** 2 for m in moves) / len(moves)
    return {
        "entry_count": len(rows),
        "sample_size": sample_24h,
        "avg_move_pct": round(avg, 2),
        "entry_win_rate": round(wr, 3),
        "move_std": round(variance**0.5, 2),
    }


def prepare_entries(db: Database, *, full: bool = False) -> None:
    """Backfill missing entries and refresh forward prices in bounded batches."""
    backfill_entries_from_trades(db)
    total = 0
    while True:
        n = fill_forward_prices(db)
        total += n
        if n == 0 or not full:
            break
