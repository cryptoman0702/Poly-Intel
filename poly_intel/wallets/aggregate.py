from __future__ import annotations

import sqlite3
from collections import defaultdict
from typing import Any

from poly_intel.db import Database


def load_wallet_trades(db: Database, wallet: str) -> list[dict[str, Any]]:
    """Trades for one wallet only (incremental scoring)."""
    with db.connect() as conn:
        rows = conn.execute(
            """
            SELECT
                t.proxy_wallet AS wallet,
                t.side,
                t.price,
                t.probability_pct,
                t.volume_usd,
                t.condition_id,
                t.slug,
                t.outcome,
                t.trade_timestamp,
                t.transaction_hash,
                t.trader_name,
                COALESCE(m.category, '') AS category
            FROM trades t
            LEFT JOIN markets m ON (
                (t.condition_id IS NOT NULL AND m.condition_id = t.condition_id)
                OR (t.slug IS NOT NULL AND m.slug = t.slug)
            )
            WHERE t.proxy_wallet = ?
            ORDER BY t.trade_timestamp ASC
            """,
            (wallet.lower(),),
        ).fetchall()
    out: list[dict[str, Any]] = []
    for row in rows:
        d = dict(row)
        d["wallet"] = d["wallet"].lower()
        d["side"] = (d.get("side") or "").upper()
        out.append(d)
    return out


def load_wallet_trade_groups(db: Database) -> dict[str, list[dict[str, Any]]]:
    """All trades grouped by wallet, with market category when available."""
    with db.connect() as conn:
        rows = conn.execute(
            """
            SELECT
                t.proxy_wallet AS wallet,
                t.side,
                t.price,
                t.probability_pct,
                t.volume_usd,
                t.condition_id,
                t.slug,
                t.outcome,
                t.trade_timestamp,
                t.transaction_hash,
                t.trader_name,
                COALESCE(m.category, '') AS category
            FROM trades t
            LEFT JOIN markets m ON (
                (t.condition_id IS NOT NULL AND m.condition_id = t.condition_id)
                OR (t.slug IS NOT NULL AND m.slug = t.slug)
            )
            ORDER BY t.proxy_wallet, t.trade_timestamp ASC
            """
        ).fetchall()

    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        d = dict(row)
        d["wallet"] = d["wallet"].lower()
        d["side"] = (d.get("side") or "").upper()
        groups[d["wallet"]].append(d)
    return dict(groups)


def slug_price_series_for_slugs(
    db: Database, slugs: set[str]
) -> dict[str, list[tuple[int, float]]]:
    """Price history for specific markets only (incremental scoring)."""
    slugs = {s for s in slugs if s}
    if not slugs:
        return {}
    placeholders = ",".join("?" * len(slugs))
    with db.connect() as conn:
        rows = conn.execute(
            f"""
            SELECT slug, trade_timestamp, price
            FROM trades
            WHERE slug IN ({placeholders})
              AND price > 0 AND price <= 1
            ORDER BY slug, trade_timestamp ASC
            """,
            tuple(slugs),
        ).fetchall()
    series: dict[str, list[tuple[int, float]]] = defaultdict(list)
    for r in rows:
        series[r["slug"]].append((int(r["trade_timestamp"]), float(r["price"])))
    return dict(series)


def global_slug_price_series(db: Database) -> dict[str, list[tuple[int, float]]]:
    """Per-slug chronological (timestamp, price) for early-entry benchmarks."""
    with db.connect() as conn:
        rows = conn.execute(
            """
            SELECT slug, trade_timestamp, price
            FROM trades
            WHERE slug IS NOT NULL AND slug != '' AND price > 0 AND price <= 1
            ORDER BY slug, trade_timestamp ASC
            """
        ).fetchall()
    series: dict[str, list[tuple[int, float]]] = defaultdict(list)
    for r in rows:
        series[r["slug"]].append((int(r["trade_timestamp"]), float(r["price"])))
    return dict(series)
