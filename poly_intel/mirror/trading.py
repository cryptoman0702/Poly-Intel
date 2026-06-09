from __future__ import annotations

import logging
import time
from datetime import datetime
from typing import Any

from poly_intel.config import mirror_copy_delay_sec
from poly_intel.db import Database, utc_now_iso
from poly_intel.wallets.entries import (
    mirror_execution_price,
    outcome_key,
    outcome_price_series_for_keys,
    price_at_horizon,
)

logger = logging.getLogger(__name__)

MIRROR_LIVE_KEY = "mirror_copy_live"

# Holding horizons for PnL simulation (seconds)
HORIZONS = (15 * 60, 30 * 60, 60 * 60)
HORIZON_PRICE_COLS = ("price_15m", "price_30m", "price_1h")
HORIZON_PNL_COLS = ("pnl_15m", "pnl_30m", "pnl_1h")
HORIZON_LABELS = ("15m", "30m", "1h")

# Ignore seeded / manual test rows in dashboard ledger
_TEST_WALLET_PREFIXES = ("0xtest",)
_MAX_COPY_DELAY_SEC = 60  # live ingest→copy only (not on-chain trade_timestamp lag)


def _is_test_mirror_row(wallet: str | None, slug: str | None, trade_ts: int | None) -> bool:
    w = (wallet or "").lower()
    s = (slug or "").lower()
    if any(w.startswith(p) for p in _TEST_WALLET_PREFIXES):
        return True
    if s.startswith("test-") or s == "test-market":
        return True
    if trade_ts is not None and int(trade_ts) > 2_000_000_000:
        return True
    return False


def _parse_iso_ts(value: str | None) -> float | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError):
        return None


def _copy_delay_sec(row: dict[str, Any]) -> float | None:
    """Simulated bot execution delay (received → execution timestamp on ledger)."""
    received_ts = _parse_iso_ts(row.get("source_received_at"))
    exec_ts = row.get("trade_ts")
    if received_ts is not None and exec_ts is not None:
        lag = float(exec_ts) - received_ts
        if 0 <= lag <= 60:
            return round(lag, 1)
    mirror_ts = _parse_iso_ts(row.get("mirror_created_at"))
    if received_ts is not None and mirror_ts is not None:
        lag = mirror_ts - received_ts
        if 0 <= lag <= _MAX_COPY_DELAY_SEC:
            return round(lag, 1)
    return None


def _fmt_cents(price: float | None) -> str:
    if price is None:
        return "—"
    return f"{float(price) * 100:.1f}¢"


def ensure_mirror_live(db: Database) -> None:
    """Live-only mirror copy: no historical activation."""
    db.init_schema()
    with db.connect() as conn:
        if conn.execute(
            "SELECT 1 FROM sync_state WHERE key = ?", (MIRROR_LIVE_KEY,)
        ).fetchone():
            return
    with db.session() as conn:
        conn.execute(
            """
            INSERT INTO sync_state (key, value) VALUES (?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value
            """,
            (MIRROR_LIVE_KEY, str(int(time.time()))),
        )
    logger.info("Mirror copy trading: live tracking enabled")


def activate_mirror_on_signal(
    db: Database, wallet: str, *, score: float | None = None
) -> None:
    """Start mirroring this wallet after any signal (single or cluster)."""
    ensure_mirror_live(db)
    wallet = wallet.lower()
    with db.session() as conn:
        conn.execute(
            """
            INSERT INTO mirror_follow (wallet, activated_at, signal_score, status)
            VALUES (?, ?, ?, 'active')
            ON CONFLICT(wallet) DO UPDATE SET
                status = 'active',
                signal_score = COALESCE(excluded.signal_score, mirror_follow.signal_score)
            """,
            (wallet, int(time.time()), score),
        )


def activate_mirror_cluster(
    db: Database, wallets: list[str], scores: dict[str, float] | None = None
) -> None:
    """Activate mirror copy for every wallet in a cluster signal."""
    for wallet in wallets:
        score = (scores or {}).get(wallet.lower())
        activate_mirror_on_signal(db, wallet, score=score)
    logger.info("Mirror cluster: following %d wallets", len(wallets))


def _fetch_cluster_buy_trades(
    db: Database,
    wallets: list[str],
    *,
    condition_id: str | None,
    slug: str | None,
    outcome: str,
    since_ts: int,
) -> list[dict[str, Any]]:
    """Recent BUY rows on one market/outcome for wallets in a cluster."""
    wallets = [w.lower() for w in wallets if w]
    if not wallets:
        return []
    if condition_id:
        market_clause = "LOWER(t.condition_id) = ?"
        market_arg = condition_id.lower()
    elif slug:
        market_clause = "LOWER(t.slug) = ?"
        market_arg = slug.lower()
    else:
        return []
    outcome_key = outcome.strip().lower()
    placeholders = ",".join("?" * len(wallets))
    with db.connect() as conn:
        rows = conn.execute(
            f"""
            SELECT
                t.id, t.transaction_hash, t.proxy_wallet, t.side, t.size, t.price,
                t.probability_pct, t.volume_usd, t.condition_id, t.market_id,
                t.slug, t.title, t.outcome, t.asset_id, t.trade_timestamp
            FROM trades t
            WHERE t.proxy_wallet IN ({placeholders})
              AND t.side = 'BUY'
              AND t.trade_timestamp >= ?
              AND {market_clause}
              AND LOWER(COALESCE(t.outcome, '')) = ?
            ORDER BY t.trade_timestamp ASC, t.id ASC
            """,
            (*wallets, since_ts, market_arg, outcome_key),
        ).fetchall()
    return [
        {
            "id": r["id"],
            "transaction_hash": r["transaction_hash"],
            "proxy_wallet": r["proxy_wallet"],
            "side": r["side"],
            "size": r["size"],
            "price": r["price"],
            "probability_pct": r["probability_pct"],
            "volume_usd": r["volume_usd"],
            "condition_id": r["condition_id"],
            "market_id": r["market_id"],
            "slug": r["slug"],
            "title": r["title"],
            "outcome": r["outcome"],
            "asset_id": r["asset_id"],
            "trade_timestamp": r["trade_timestamp"],
        }
        for r in rows
    ]


def mirror_cluster_entry(
    db: Database,
    *,
    wallets: list[str],
    scores: dict[str, float] | None,
    condition_id: str | None,
    slug: str | None,
    outcome: str,
    since_ts: int,
) -> int:
    """Follow cluster wallets and mirror each of their recent BUYs on this market."""
    signal_ts = int(time.time())
    activate_mirror_cluster(db, wallets, scores=scores)
    trades = _fetch_cluster_buy_trades(
        db,
        wallets,
        condition_id=condition_id,
        slug=slug,
        outcome=outcome,
        since_ts=since_ts,
    )
    copied = 0
    for trade in trades:
        if process_mirror_trade(db, trade, signal_ts=signal_ts):
            copied += 1
    logger.info(
        "Mirror cluster: recorded %d/%d BUY(s) across %d wallet(s)",
        copied,
        len(trades),
        len(wallets),
    )
    return copied


def _is_following(db: Database, wallet: str) -> bool:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT 1 FROM mirror_follow WHERE wallet = ? AND status = 'active'",
            (wallet.lower(),),
        ).fetchone()
    return row is not None


def _ledger_dedup(wallet: str, trade_id: int) -> str:
    return f"mirror:{wallet.lower()}:{trade_id}"


def _trade_received_ts(db: Database, trade: dict[str, Any]) -> float:
    parsed = _parse_iso_ts(trade.get("received_at"))
    if parsed is not None:
        return parsed
    trade_id = trade.get("id")
    if trade_id is not None:
        with db.connect() as conn:
            row = conn.execute(
                "SELECT received_at FROM trades WHERE id = ?", (int(trade_id),)
            ).fetchone()
        parsed = _parse_iso_ts(row["received_at"] if row else None)
        if parsed is not None:
            return parsed
    return time.time()


def _resolve_mirror_fill(
    db: Database,
    trade: dict[str, Any],
    *,
    signal_ts: int | None = None,
    side: str = "BUY",
) -> tuple[float, float, float, int, float, float] | None:
    """
    Copy fill: same USD as leader, price from market at copy time (after bot delay).
    Returns mirror_price, copy_volume_usd, copy_shares, exec_ts, leader_price,
    leader_volume_usd.
    """
    leader_price = float(trade.get("price") or 0)
    leader_volume = float(trade.get("volume_usd") or 0)
    if leader_price <= 0 or leader_price > 1 or leader_volume <= 0:
        return None

    received_ts = _trade_received_ts(db, trade)
    delay_sec = mirror_copy_delay_sec()
    if signal_ts is not None:
        # Cluster batch: shared signal moment + per-trade jitter already in delay
        received_ts = min(received_ts, float(signal_ts))

    leader_ts = int(trade.get("trade_timestamp") or received_ts)
    okey = outcome_key(trade).lower()
    mirror_price, exec_ts = mirror_execution_price(
        db,
        okey,
        leader_price,
        leader_ts,
        received_ts,
        delay_sec,
        exclude_trade_id=trade.get("id"),
    )

    copy_volume = leader_volume
    copy_shares = copy_volume / mirror_price
    return (
        mirror_price,
        copy_volume,
        copy_shares,
        exec_ts,
        leader_price,
        leader_volume,
    )


def process_mirror_trade(
    db: Database, trade: dict[str, Any], *, signal_ts: int | None = None
) -> bool:
    """Mirror a followed wallet's BUY/SELL at signal-time price. Returns True if recorded."""
    wallet = (trade.get("proxy_wallet") or "").lower()
    if not wallet:
        return False
    if not _is_following(db, wallet):
        logger.debug("Mirror skip — not following %s", wallet[:10])
        return False
    trade_id = trade.get("id")
    if trade_id is None:
        logger.debug("Mirror skip — trade has no id for %s", wallet[:10])
        return False
    side = (trade.get("side") or "").upper()

    fill = _resolve_mirror_fill(db, trade, signal_ts=signal_ts, side=side)
    if not fill:
        logger.debug("Mirror skip — bad price/volume wallet=%s", wallet[:10])
        return False
    mirror_price, volume_usd, shares, mirror_ts, source_price, leader_volume = fill

    dedup = _ledger_dedup(wallet, int(trade_id))
    with db.connect() as conn:
        if conn.execute(
            "SELECT 1 FROM mirror_ledger WHERE dedup_key = ?", (dedup,)
        ).fetchone():
            logger.debug("Mirror skip — already copied trade %s", trade_id)
            return False

    okey = outcome_key(trade).lower()

    if side == "BUY":
        _mirror_buy(
            db, wallet=wallet, trade=trade, dedup=dedup,
            okey=okey, price=mirror_price, volume_usd=volume_usd,
            shares=shares, trade_ts=mirror_ts, trade_id=int(trade_id),
        )
        logger.info(
            "Mirror BUY %s — leader $%.0f @ %.1f¢ → copy $%.0f @ %.1f¢ (%.1fs delay)",
            wallet[:10],
            leader_volume,
            source_price * 100,
            volume_usd,
            mirror_price * 100,
            mirror_ts - _trade_received_ts(db, trade),
        )
    elif side == "SELL":
        _mirror_sell(
            db, wallet=wallet, trade=trade, dedup=dedup,
            okey=okey, price=mirror_price, volume_usd=volume_usd,
            shares=shares, trade_ts=mirror_ts, trade_id=int(trade_id),
        )
        logger.info(
            "Mirror SELL %s — leader @ %.1f¢ → copy @ %.1f¢",
            wallet[:10],
            source_price * 100,
            mirror_price * 100,
        )
    else:
        return False
    return True


def _mirror_buy(
    db: Database, *, wallet: str, trade: dict[str, Any],
    dedup: str, okey: str, price: float, volume_usd: float,
    shares: float, trade_ts: int, trade_id: int,
) -> None:
    with db.session() as conn:
        conn.execute(
            """
            INSERT INTO mirror_ledger (
                follow_wallet, side, dedup_key, source_trade_id, outcome_key,
                slug, title, outcome, price, volume_usd, shares, trade_ts, created_at
            ) VALUES (?, 'BUY', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                wallet, dedup, trade_id, okey,
                trade.get("slug"), trade.get("title"), trade.get("outcome"),
                price, volume_usd, shares, trade_ts, utc_now_iso(),
            ),
        )
        row = conn.execute(
            "SELECT id, shares, cost_basis_usd FROM mirror_positions WHERE follow_wallet = ? AND outcome_key = ?",
            (wallet, okey),
        ).fetchone()
        if row:
            new_shares = float(row["shares"]) + shares
            new_cost = float(row["cost_basis_usd"]) + volume_usd
            avg = new_cost / new_shares if new_shares > 0 else price
            conn.execute(
                """
                UPDATE mirror_positions
                SET shares = ?, cost_basis_usd = ?, avg_entry_price = ?,
                    last_trade_ts = ?, updated_at = ?
                WHERE id = ?
                """,
                (new_shares, new_cost, avg, trade_ts, utc_now_iso(), row["id"]),
            )
        else:
            conn.execute(
                """
                INSERT INTO mirror_positions (
                    follow_wallet, outcome_key, slug, title, outcome,
                    shares, cost_basis_usd, avg_entry_price, opened_at,
                    last_trade_ts, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    wallet, okey,
                    trade.get("slug"), trade.get("title"), trade.get("outcome"),
                    shares, volume_usd, price,
                    trade_ts, trade_ts, utc_now_iso(),
                ),
            )


def _mirror_sell(
    db: Database, *, wallet: str, trade: dict[str, Any],
    dedup: str, okey: str, price: float, volume_usd: float,
    shares: float, trade_ts: int, trade_id: int,
) -> None:
    with db.connect() as conn:
        pos = conn.execute(
            """
            SELECT id, shares, cost_basis_usd, avg_entry_price
            FROM mirror_positions WHERE follow_wallet = ? AND outcome_key = ?
            """,
            (wallet, okey),
        ).fetchone()
        if not pos or float(pos["shares"]) <= 0:
            logger.debug("Mirror sell skipped — no position for %s %s", wallet[:10], okey)
            return

        our_shares = float(pos["shares"])
        sell_shares = min(our_shares, shares)
        if sell_shares <= 0:
            return
        avg_entry = float(pos["avg_entry_price"])
        proceeds = sell_shares * price
        cost_removed = sell_shares * avg_entry
        realized_pnl = round(proceeds - cost_removed, 2)
        actual_vol = round(sell_shares * price, 2)

        conn.execute(
            """
            INSERT INTO mirror_ledger (
                follow_wallet, side, dedup_key, source_trade_id, outcome_key,
                slug, title, outcome, price, volume_usd, shares, trade_ts,
                realized_pnl_usd, created_at
            ) VALUES (?, 'SELL', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                wallet, dedup, trade_id, okey,
                trade.get("slug"), trade.get("title"), trade.get("outcome"),
                price, actual_vol, sell_shares, trade_ts, realized_pnl, utc_now_iso(),
            ),
        )
        remaining = our_shares - sell_shares
        remaining_cost = float(pos["cost_basis_usd"]) - cost_removed
        if remaining <= 1e-9:
            conn.execute("DELETE FROM mirror_positions WHERE id = ?", (pos["id"],))
        else:
            conn.execute(
                """
                UPDATE mirror_positions
                SET shares = ?, cost_basis_usd = ?, last_trade_ts = ?, updated_at = ?
                WHERE id = ?
                """,
                (remaining, max(0.0, remaining_cost), trade_ts, utc_now_iso(), pos["id"]),
            )


def fill_horizon_pnl(db: Database, *, batch_limit: int = 400) -> int:
    """Compute 15m/30m/1h prices and PnL for BUY ledger rows that are missing them."""
    db.init_schema()
    now = int(time.time())
    with db.connect() as conn:
        rows = conn.execute(
            """
            SELECT id, outcome_key, price, shares, trade_ts
            FROM mirror_ledger
            WHERE side = 'BUY'
              AND (pnl_15m IS NULL OR pnl_30m IS NULL OR pnl_1h IS NULL)
            ORDER BY trade_ts ASC
            LIMIT ?
            """,
            (batch_limit,),
        ).fetchall()
    if not rows:
        return 0

    keys = {(r["outcome_key"] or "").lower() for r in rows}
    series = outcome_price_series_for_keys(db, keys)
    updated = 0
    with db.session() as conn:
        for row in rows:
            entry_ts = int(row["trade_ts"])
            entry_price = float(row["price"])
            shares = float(row["shares"])
            okey = (row["outcome_key"] or "").lower()
            oseries = series.get(okey) or []
            updates: dict[str, Any] = {}
            for horizon, pcol, plcol in zip(HORIZONS, HORIZON_PRICE_COLS, HORIZON_PNL_COLS):
                if now < entry_ts + horizon:
                    continue
                mark = price_at_horizon(oseries, entry_ts, horizon)
                if mark is None:
                    continue
                pnl = round(shares * (float(mark) - entry_price), 2)
                updates[pcol] = mark
                updates[plcol] = pnl
            if not updates:
                continue
            sets = ", ".join(f"{k} = ?" for k in updates)
            conn.execute(
                f"UPDATE mirror_ledger SET {sets} WHERE id = ?",
                (*updates.values(), row["id"]),
            )
            updated += 1
    return updated


def _should_refresh_marks(db: Database, interval_sec: int = 30) -> bool:
    key = "mirror_marks_refreshed_at"
    now = int(time.time())
    with db.connect() as conn:
        row = conn.execute(
            "SELECT value FROM sync_state WHERE key = ?", (key,)
        ).fetchone()
        if row and now - int(row["value"]) < interval_sec:
            return False
    with db.session() as conn:
        conn.execute(
            """
            INSERT INTO sync_state (key, value) VALUES (?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value
            """,
            (key, str(now)),
        )
    return True


def refresh_mirror_marks(db: Database) -> int:
    """Update mark price and unrealized PnL on open mirror positions."""
    db.init_schema()
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT id, outcome_key, shares, avg_entry_price FROM mirror_positions"
        ).fetchall()
    if not rows:
        return 0
    keys = {(r["outcome_key"] or "").lower() for r in rows}
    series = outcome_price_series_for_keys(db, keys)
    updated = 0
    with db.session() as conn:
        for row in rows:
            oseries = series.get((row["outcome_key"] or "").lower()) or []
            if not oseries:
                continue
            mark = oseries[-1][1]
            shares = float(row["shares"])
            avg = float(row["avg_entry_price"])
            unrealized = round(shares * (mark - avg), 2)
            conn.execute(
                """
                UPDATE mirror_positions
                SET mark_price = ?, unrealized_pnl_usd = ?, updated_at = ?
                WHERE id = ?
                """,
                (mark, unrealized, utc_now_iso(), row["id"]),
            )
            updated += 1
    return updated


def mirror_wallet_stats(
    db: Database, *, refresh_marks: bool = True, refresh_horizons: bool = True
) -> list[dict[str, Any]]:
    db.init_schema()
    if refresh_marks and _should_refresh_marks(db):
        refresh_mirror_marks(db)
    if refresh_horizons:
        fill_horizon_pnl(db)
    with db.connect() as conn:
        wallets = conn.execute(
            """
            SELECT
                f.wallet,
                f.activated_at,
                f.signal_score,
                ws.score AS wallet_score,
                ws.top_category AS wallet_focus,
                COALESCE(l.buys, 0) AS mirror_buys,
                COALESCE(l.sells, 0) AS mirror_sells,
                COALESCE(l.realized_pnl, 0) AS realized_pnl_usd,
                COALESCE(p.open_positions, 0) AS open_positions,
                COALESCE(p.unrealized_pnl, 0) AS unrealized_pnl_usd,
                COALESCE(p.exposure, 0) AS open_exposure_usd,
                COALESCE(l.avg_pnl_15m, 0) AS avg_pnl_15m,
                COALESCE(l.avg_pnl_30m, 0) AS avg_pnl_30m,
                COALESCE(l.avg_pnl_1h, 0) AS avg_pnl_1h,
                COALESCE(l.avg_buy_volume, 0) AS avg_investment_usd,
                COALESCE(l.n_15m, 0) AS n_15m,
                COALESCE(l.n_30m, 0) AS n_30m,
                COALESCE(l.n_1h, 0) AS n_1h
            FROM mirror_follow f
            LEFT JOIN (
                SELECT
                    follow_wallet,
                    SUM(CASE WHEN side = 'BUY' THEN 1 ELSE 0 END) AS buys,
                    SUM(CASE WHEN side = 'SELL' THEN 1 ELSE 0 END) AS sells,
                    COALESCE(SUM(realized_pnl_usd), 0) AS realized_pnl,
                    AVG(CASE WHEN side = 'BUY' THEN volume_usd END) AS avg_buy_volume,
                    AVG(pnl_15m) AS avg_pnl_15m,
                    AVG(pnl_30m) AS avg_pnl_30m,
                    AVG(pnl_1h) AS avg_pnl_1h,
                    SUM(CASE WHEN pnl_15m IS NOT NULL THEN 1 ELSE 0 END) AS n_15m,
                    SUM(CASE WHEN pnl_30m IS NOT NULL THEN 1 ELSE 0 END) AS n_30m,
                    SUM(CASE WHEN pnl_1h IS NOT NULL THEN 1 ELSE 0 END) AS n_1h
                FROM mirror_ledger
                GROUP BY follow_wallet
            ) l ON l.follow_wallet = f.wallet
            LEFT JOIN (
                SELECT
                    follow_wallet,
                    COUNT(*) AS open_positions,
                    COALESCE(SUM(unrealized_pnl_usd), 0) AS unrealized_pnl,
                    COALESCE(SUM(cost_basis_usd), 0) AS exposure
                FROM mirror_positions
                GROUP BY follow_wallet
            ) p ON p.follow_wallet = f.wallet
            LEFT JOIN wallet_scores ws ON ws.wallet = f.wallet
            WHERE f.status = 'active'
            ORDER BY (COALESCE(l.realized_pnl, 0) + COALESCE(p.unrealized_pnl, 0)) DESC
            """
        ).fetchall()
        sell_wins: dict[str, int] = {}
        for row in conn.execute(
            """
            SELECT follow_wallet,
                   SUM(CASE WHEN realized_pnl_usd > 0 THEN 1 ELSE 0 END) AS w
            FROM mirror_ledger WHERE side = 'SELL'
            GROUP BY follow_wallet
            """
        ).fetchall():
            sell_wins[row["follow_wallet"]] = int(row["w"] or 0)

    out: list[dict[str, Any]] = []
    for r in wallets:
        realized = round(float(r["realized_pnl_usd"] or 0), 2)
        unrealized = round(float(r["unrealized_pnl_usd"] or 0), 2)
        sells = int(r["mirror_sells"] or 0)
        wins = sell_wins.get(r["wallet"], 0)
        out.append({
            "wallet": r["wallet"],
            "activated_at": r["activated_at"],
            "signal_score": r["signal_score"],
            "score": float(r["wallet_score"] or r["signal_score"] or 0),
            "top_category": r["wallet_focus"] or "Unknown",
            "mirror_buys": int(r["mirror_buys"] or 0),
            "mirror_sells": sells,
            "mirror_trades": int(r["mirror_buys"] or 0) + sells,
            "realized_pnl_usd": realized,
            "unrealized_pnl_usd": unrealized,
            "total_pnl_usd": round(realized + unrealized, 2),
            "open_positions": int(r["open_positions"] or 0),
            "open_exposure_usd": round(float(r["open_exposure_usd"] or 0), 2),
            "sell_win_rate": round(wins / sells, 3) if sells else None,
            "avg_pnl_15m": round(float(r["avg_pnl_15m"] or 0), 2),
            "avg_pnl_30m": round(float(r["avg_pnl_30m"] or 0), 2),
            "avg_pnl_1h": round(float(r["avg_pnl_1h"] or 0), 2),
            "avg_investment_usd": round(float(r["avg_investment_usd"] or 0), 2),
            "n_15m": int(r["n_15m"] or 0),
            "n_30m": int(r["n_30m"] or 0),
            "n_1h": int(r["n_1h"] or 0),
        })
    return out


def list_mirror_ledger(db: Database, *, limit: int = 80) -> list[dict[str, Any]]:
    db.init_schema()
    with db.connect() as conn:
        rows = conn.execute(
            """
            SELECT
                ml.id,
                ml.follow_wallet,
                ml.side,
                ml.slug,
                ml.title,
                ml.outcome,
                ml.price AS mirror_price,
                ml.volume_usd AS mirror_volume_usd,
                ml.shares AS mirror_shares,
                ml.trade_ts,
                ml.realized_pnl_usd,
                ml.pnl_15m,
                ml.pnl_30m,
                ml.pnl_1h,
                ml.price_15m,
                ml.price_30m,
                ml.price_1h,
                ml.source_trade_id,
                ml.created_at AS mirror_created_at,
                t.price AS source_price,
                t.volume_usd AS source_volume_usd,
                t.probability_pct AS source_probability_pct,
                t.trade_timestamp AS source_trade_ts,
                t.received_at AS source_received_at,
                t.size AS source_size
            FROM mirror_ledger ml
            LEFT JOIN trades t ON t.id = ml.source_trade_id
            WHERE LOWER(COALESCE(ml.follow_wallet, '')) NOT LIKE '0xtest%'
              AND LOWER(COALESCE(ml.slug, '')) NOT LIKE 'test-%'
              AND ml.trade_ts < 2000000000
            ORDER BY ml.trade_ts DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        row = dict(r)
        if _is_test_mirror_row(row.get("follow_wallet"), row.get("slug"), row.get("trade_ts")):
            continue
        out.append(_mirror_ledger_row(row))
    return out


def _entry_pct(price: float | None, probability_pct: float | None) -> float | None:
    if probability_pct is not None:
        return round(float(probability_pct), 2)
    if price is not None:
        p = float(price)
        if 0 <= p <= 1:
            return round(p * 100, 2)
    return None


def _source_horizon_pnl(
    volume_usd: float | None, entry_price: float | None, mark_price: float | None
) -> float | None:
    if volume_usd is None or entry_price is None or mark_price is None:
        return None
    ep = float(entry_price)
    if ep <= 0:
        return None
    shares = float(volume_usd) / ep
    return round(shares * (float(mark_price) - ep), 2)


def _mirror_ledger_row(row: dict[str, Any]) -> dict[str, Any]:
    """Flatten mirror vs source trade comparison for the dashboard."""
    mirror_price = row.pop("mirror_price", None)
    mirror_volume = row.pop("mirror_volume_usd", None)
    mirror_shares = row.pop("mirror_shares", None)
    source_price = row.get("source_price")
    source_volume = row.get("source_volume_usd")
    source_size = row.get("source_size")

    mirror_entry_pct = _entry_pct(mirror_price, None)
    source_entry_pct = _entry_pct(source_price, row.get("source_probability_pct"))

    leader_shares = (
        float(source_size)
        if source_size is not None and float(source_size) > 0
        else (float(source_volume) / float(source_price) if source_price and source_volume else None)
    )
    copy_shares = float(mirror_shares) if mirror_shares is not None else None

    out: dict[str, Any] = {
        **row,
        "price": mirror_price,
        "volume_usd": mirror_volume,
        "shares": mirror_shares,
        "mirror_entry_pct": mirror_entry_pct,
        "source_entry_pct": source_entry_pct,
        "leader_shares": round(leader_shares, 2) if leader_shares else None,
        "copy_shares": round(copy_shares, 2) if copy_shares else None,
        "entry_pct_delta": (
            round(mirror_entry_pct - source_entry_pct, 3)
            if mirror_entry_pct is not None and source_entry_pct is not None
            else None
        ),
        "entry_slippage_pp": (
            round(mirror_entry_pct - source_entry_pct, 2)
            if mirror_entry_pct is not None and source_entry_pct is not None
            else None
        ),
        "leader_breakdown": (
            f"${float(source_volume):.2f} · {leader_shares:.2f} sh @ {_fmt_cents(source_price)}"
            if source_volume and leader_shares and source_price
            else None
        ),
        "copy_breakdown": (
            f"${float(mirror_volume):.2f} · {copy_shares:.2f} sh @ {_fmt_cents(mirror_price)}"
            if mirror_volume and copy_shares and mirror_price
            else None
        ),
        "source_volume_usd": source_volume,
        "size_delta_usd": (
            round(float(mirror_volume) - float(source_volume), 2)
            if mirror_volume is not None and source_volume is not None
            else None
        ),
        "copy_delay_sec": _copy_delay_sec(row),
        "source_received_ts": (
            int(_parse_iso_ts(row.get("source_received_at")))
            if _parse_iso_ts(row.get("source_received_at")) is not None
            else None
        ),
        "mirror_signal_ts": row.get("trade_ts"),
        "source_trade_ts": row.get("source_trade_ts"),
    }

    for horizon, pcol, plcol in zip(
        HORIZON_LABELS, HORIZON_PRICE_COLS, HORIZON_PNL_COLS
    ):
        mark = row.get(pcol)
        source_pnl = _source_horizon_pnl(source_volume, source_price, mark)
        mirror_pnl = row.get(plcol)
        out[f"source_pnl_{horizon}"] = source_pnl
        out[f"pnl_{horizon}_delta"] = (
            round(float(mirror_pnl) - source_pnl, 2)
            if mirror_pnl is not None and source_pnl is not None
            else None
        )

    if row.get("side") == "SELL" and source_price is not None and mirror_price is not None:
        source_sell_pct = _entry_pct(source_price, row.get("source_probability_pct"))
        mirror_sell_pct = _entry_pct(mirror_price, None)
        out["source_sell_pct"] = source_sell_pct
        out["mirror_sell_pct"] = mirror_sell_pct
        out["entry_pct_delta"] = (
            round(mirror_sell_pct - source_sell_pct, 3)
            if source_sell_pct is not None and mirror_sell_pct is not None
            else None
        )
        sp = float(source_volume or 0)
        mp = float(mirror_volume or 0)
        out["sell_proceeds_delta_usd"] = round(mp - sp, 2) if sp or mp else None

    return out


def mirror_summary(db: Database) -> dict[str, Any]:
    from poly_intel.config import MIRROR_COPY_DELAY_MAX, MIRROR_COPY_DELAY_MIN

    rows = mirror_wallet_stats(db)
    return {
        "following": len(rows),
        "total_pnl_usd": round(sum(s["total_pnl_usd"] for s in rows), 2),
        "realized_pnl_usd": round(sum(s["realized_pnl_usd"] for s in rows), 2),
        "open_positions": sum(s["open_positions"] for s in rows),
        "copy_delay_min_sec": min(MIRROR_COPY_DELAY_MIN, MIRROR_COPY_DELAY_MAX),
        "copy_delay_max_sec": max(MIRROR_COPY_DELAY_MIN, MIRROR_COPY_DELAY_MAX),
    }
