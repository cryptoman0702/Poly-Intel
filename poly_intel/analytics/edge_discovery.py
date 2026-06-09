from __future__ import annotations

import json
import time
from collections import Counter, defaultdict
from typing import Any

from poly_intel.analytics.market_category import category_sort_key, classify_market, is_crypto_updown_5m_market
from poly_intel.config import CLUSTER_MIN_WALLETS
from poly_intel.db import Database
from poly_intel.wallets.entries import outcome_price_series_for_keys, price_at_horizon

# Horizons for holding-period research (mirror ledger stores 15m/30m/1h only).
HOLD_HORIZONS: tuple[tuple[int, str], ...] = (
    (15 * 60, "15m"),
    (30 * 60, "30m"),
    (60 * 60, "1h"),
    (6 * 60 * 60, "6h"),
    (24 * 60 * 60, "24h"),
)

STORED_PNL: dict[str, str] = {
    "15m": "pnl_15m",
    "30m": "pnl_30m",
    "1h": "pnl_1h",
}

SCORE_BANDS: tuple[tuple[float, float, str], ...] = (
    (95, 101, "95–100"),
    (90, 95, "90–95"),
    (85, 90, "85–90"),
    (80, 85, "80–85"),
    (75, 80, "75–80"),
    (0, 75, "below-75"),
)

def _signals_for_tier(
    signals: list[dict[str, Any]], min_wallets: int
) -> list[dict[str, Any]]:
    return [s for s in signals if int(s.get("wallet_count") or 0) >= min_wallets]


def _tier_summary(
    signals: list[dict[str, Any]], min_wallets: int, label: str
) -> dict[str, Any]:
    subset = _signals_for_tier(signals, min_wallets)
    return {"label": label, "min_wallets": min_wallets, **_aggregate_metrics(subset, horizon="1h")}


CONSENSUS_TYPES: tuple[tuple[int, str], ...] = (
    (2, "2-wallet"),
    (3, "3-wallet"),
    (5, "5-wallet"),
    (10, "10-wallet"),
)


def confidence_summary(n: int) -> str:
    if n < 30:
        return "LOW"
    if n < 100:
        return "MEDIUM"
    return "HIGH"


def confidence_detail(n: int) -> str:
    if n < 10:
        return "IGNORE"
    if n < 30:
        return "Early signal"
    if n < 100:
        return "Watch carefully"
    if n < 300:
        return "Trustworthy"
    return "Strong evidence"


def _load_market_meta(conn, slugs: list[str]) -> dict[str, dict[str, str | None]]:
    """Slug -> market category/title for signal classification."""
    keys = [s.lower() for s in slugs if s]
    if not keys:
        return {}
    out: dict[str, dict[str, str | None]] = {}
    chunk = 400
    for i in range(0, len(keys), chunk):
        batch = keys[i : i + chunk]
        placeholders = ",".join("?" * len(batch))
        for row in conn.execute(
            f"""
            SELECT LOWER(slug) AS slug, category, title
            FROM markets
            WHERE LOWER(slug) IN ({placeholders})
            """,
            batch,
        ).fetchall():
            out[row["slug"]] = {
                "category": row["category"],
                "title": row["title"],
            }
    missing = [s for s in keys if s not in out]
    for i in range(0, len(missing), chunk):
        batch = missing[i : i + chunk]
        placeholders = ",".join("?" * len(batch))
        for row in conn.execute(
            f"""
            SELECT LOWER(slug) AS slug, MAX(title) AS title
            FROM trades
            WHERE LOWER(slug) IN ({placeholders})
            GROUP BY LOWER(slug)
            """,
            batch,
        ).fetchall():
            out.setdefault(row["slug"], {"category": None, "title": row["title"]})
    return out


def _score_band(avg_score: float | None) -> str | None:
    if avg_score is None:
        return None
    for lo, hi, label in SCORE_BANDS:
        if lo <= avg_score < hi:
            return label
    return SCORE_BANDS[-1][2]


def _wallet_cluster_key(wallets: list[str]) -> str:
    parts = sorted(w.lower() for w in wallets if w)
    return "+".join(w[:6] for w in parts[:5])


def _aggregate_metrics(
    signals: list[dict[str, Any]], *, horizon: str = "1h"
) -> dict[str, Any]:
    pnl_key = f"pnl_{horizon}"
    ret_key = f"return_{horizon}_pct"
    closed = [
        s
        for s in signals
        if s.get("status") == "Closed" and s.get(pnl_key) is not None
    ]
    all_with_pnl = [s for s in signals if s.get(pnl_key) is not None]
    use = closed if closed else all_with_pnl
    n = len(signals)
    n_closed = len(closed)
    if not use:
        return {
            "signals": n,
            "closed": n_closed,
            "win_rate": None,
            "avg_return_pct": None,
            "total_pnl_usd": None,
            "confidence": confidence_summary(n),
            "confidence_detail": confidence_detail(n),
        }
    pnls = [float(s[pnl_key]) for s in use]
    wins = sum(1 for p in pnls if p > 0)
    total_vol = sum(float(s.get("volume_usd") or 0) for s in use)
    total_pnl = sum(pnls)
    returns = [float(s[ret_key]) for s in use if s.get(ret_key) is not None]
    avg_ret = sum(returns) / len(returns) if returns else (
        (total_pnl / total_vol * 100.0) if total_vol > 0 else None
    )
    return {
        "signals": n,
        "closed": n_closed,
        "win_rate": round(wins / len(use), 4) if use else None,
        "avg_return_pct": round(avg_ret, 3) if avg_ret is not None else None,
        "total_pnl_usd": round(total_pnl, 2),
        "confidence": confidence_summary(n),
        "confidence_detail": confidence_detail(n),
    }


def _best_hold(signals: list[dict[str, Any]]) -> str | None:
    best_label: str | None = None
    best_ret = float("-inf")
    for _sec, label in HOLD_HORIZONS:
        ret_key = f"return_{label}_pct"
        vals = [
            float(s[ret_key])
            for s in signals
            if s.get("status") == "Closed" and s.get(ret_key) is not None
        ]
        if len(vals) < 3:
            continue
        avg = sum(vals) / len(vals)
        if avg > best_ret:
            best_ret = avg
            best_label = label
    return best_label


def _load_cluster_events(conn) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT id, slug, headline, detail, payload_json, created_ts
        FROM detected_events
        WHERE event_type = 'smart_cluster_entry'
        ORDER BY created_ts ASC
        """
    ).fetchall()
    out: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        extra: dict[str, Any] = {}
        if item.get("payload_json"):
            try:
                extra = json.loads(item["payload_json"])
            except json.JSONDecodeError:
                extra = {}
        item["extra"] = extra
        item["wallet_count"] = int(extra.get("wallet_count") or 0)
        item["wallets"] = [w.lower() for w in (extra.get("wallets") or []) if w]
        scores = extra.get("scores") or {}
        score_vals = [float(v) for v in scores.values() if v is not None]
        item["avg_score"] = round(sum(score_vals) / len(score_vals), 1) if score_vals else None
        if is_crypto_updown_5m_market(slug=item.get("slug")):
            continue
        out.append(item)
    return out


def _load_mirror_buys(conn) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT
            ml.id, ml.follow_wallet, ml.slug, ml.title, ml.outcome, ml.side,
            ml.price, ml.volume_usd, ml.shares, ml.outcome_key, ml.trade_ts,
            ml.pnl_15m, ml.pnl_30m, ml.pnl_1h,
            ml.price_15m, ml.price_30m, ml.price_1h,
            COALESCE(ws.top_category, 'Unknown') AS top_category,
            COALESCE(ws.score, 0) AS wallet_score
        FROM mirror_ledger ml
        LEFT JOIN wallet_scores ws ON ws.wallet = ml.follow_wallet
        WHERE ml.side = 'BUY'
        ORDER BY ml.trade_ts ASC
        """
    ).fetchall()
    return [dict(r) for r in rows]


def _match_copies(
    event: dict[str, Any], mirror_buys: list[dict[str, Any]], *, window_sec: int = 3600
) -> list[dict[str, Any]]:
    slug = (event.get("slug") or "").lower()
    if not slug:
        return []
    event_ts = int(event["created_ts"])
    wallets = set(event.get("wallets") or [])
    lo = event_ts - 120
    hi = event_ts + window_sec
    matched: list[dict[str, Any]] = []
    for copy in mirror_buys:
        if (copy.get("slug") or "").lower() != slug:
            continue
        ts = int(copy.get("trade_ts") or 0)
        if ts < lo or ts > hi:
            continue
        if wallets and copy["follow_wallet"].lower() not in wallets:
            continue
        matched.append(copy)
    return matched


def _copy_pnl_at_horizon(
    copy: dict[str, Any],
    horizon_sec: int,
    label: str,
    *,
    now: int,
    series: dict[str, list[tuple[int, float]]],
) -> tuple[float | None, float | None, float | None]:
    """Return pnl_usd, return_pct, exit_price for one copy at a horizon."""
    stored = STORED_PNL.get(label)
    entry_ts = int(copy["trade_ts"])
    entry_price = float(copy["price"])
    volume = float(copy["volume_usd"] or 0)
    shares = float(copy["shares"] or 0)
    if volume <= 0 or entry_price <= 0:
        return None, None, None

    pnl: float | None = None
    exit_price: float | None = None

    if stored and copy.get(stored) is not None:
        pnl = float(copy[stored])
        price_col = stored.replace("pnl_", "price_")
        if copy.get(price_col) is not None:
            exit_price = float(copy[price_col])
    elif now >= entry_ts + horizon_sec:
        okey = (copy.get("outcome_key") or "").lower()
        mark = price_at_horizon(series.get(okey) or [], entry_ts, horizon_sec)
        if mark is not None:
            exit_price = float(mark)
            pnl = round(shares * (exit_price - entry_price), 2)

    if pnl is None:
        return None, None, exit_price
    ret_pct = round(pnl / volume * 100.0, 3)
    return pnl, ret_pct, exit_price


def _build_signal(
    event: dict[str, Any],
    copies: list[dict[str, Any]],
    *,
    now: int,
    series: dict[str, list[tuple[int, float]]],
    market_meta: dict[str, dict[str, str | None]] | None = None,
) -> dict[str, Any]:
    wallets = event.get("wallets") or []
    wallet_count = event.get("wallet_count") or len(wallets)
    slug_key = (event.get("slug") or "").lower()
    meta = (market_meta or {}).get(slug_key, {})

    title = next((c.get("title") for c in copies if c.get("title")), None)
    title = title or meta.get("title") or event.get("slug") or "—"
    outcome = next((c.get("outcome") for c in copies if c.get("outcome")), "")

    wallet_cats = [c.get("top_category") for c in copies if c.get("top_category")]
    wallet_category = Counter(wallet_cats).most_common(1)[0][0] if wallet_cats else None
    category = classify_market(
        market_category=meta.get("category"),
        title=title,
        slug=event.get("slug"),
        wallet_category=wallet_category,
    )
    side = copies[0].get("side", "BUY") if copies else "BUY"

    total_vol = sum(float(c.get("volume_usd") or 0) for c in copies)
    if copies and total_vol > 0:
        entry_price = sum(float(c["price"]) * float(c["volume_usd"]) for c in copies) / total_vol
    else:
        entry_price = None

    entry_ts = min(int(c["trade_ts"]) for c in copies) if copies else int(event["created_ts"])

    signal: dict[str, Any] = {
        "event_id": event["id"],
        "created_ts": int(event["created_ts"]),
        "trade_ts": entry_ts,
        "slug": event.get("slug"),
        "title": title,
        "outcome": outcome,
        "side": side,
        "wallet_count": wallet_count,
        "wallets": wallets,
        "wallet_cluster_key": _wallet_cluster_key(wallets),
        "avg_score": event.get("avg_score"),
        "score_band": _score_band(event.get("avg_score")),
        "category": category,
        "entry_price": round(entry_price, 4) if entry_price else None,
        "volume_usd": round(total_vol, 2) if total_vol else 0.0,
        "copy_count": len(copies),
    }

    for horizon_sec, label in HOLD_HORIZONS:
        pnls: list[float] = []
        rets: list[float] = []
        exits: list[float] = []
        for copy in copies:
            pnl, ret, exit_p = _copy_pnl_at_horizon(
                copy, horizon_sec, label, now=now, series=series
            )
            if pnl is not None:
                pnls.append(pnl)
            if ret is not None:
                rets.append(ret)
            if exit_p is not None:
                exits.append(exit_p)

        if pnls:
            signal[f"pnl_{label}"] = round(sum(pnls), 2)
            signal[f"return_{label}_pct"] = (
                round(sum(pnls) / total_vol * 100.0, 3) if total_vol > 0 else None
            )
        else:
            signal[f"pnl_{label}"] = None
            signal[f"return_{label}_pct"] = None

        if exits and label == "1h":
            signal["exit_1h"] = round(sum(exits) / len(exits), 4)

    # Closed when 1h horizon has passed and we have 1h PnL data.
    if now >= entry_ts + 3600 and signal.get("pnl_1h") is not None:
        signal["status"] = "Closed"
    elif copies:
        signal["status"] = "Open"
    else:
        signal["status"] = "No copy"

    return signal


def build_edge_discovery_payload(db: Database) -> dict[str, Any]:
    """Research payload for 2/3/5-wallet consensus edge discovery."""
    db.init_schema()
    now = int(time.time())

    with db.connect() as conn:
        events = _load_cluster_events(conn)
        mirror_buys = _load_mirror_buys(conn)
        slugs = list({(e.get("slug") or "").lower() for e in events if e.get("slug")})
        market_meta = _load_market_meta(conn, slugs)

    outcome_keys = {
        (c.get("outcome_key") or "").lower()
        for c in mirror_buys
        if c.get("outcome_key")
    }
    series = outcome_price_series_for_keys(db, outcome_keys)

    all_signals: list[dict[str, Any]] = []
    for event in events:
        copies = _match_copies(event, mirror_buys)
        all_signals.append(
            _build_signal(
                event, copies, now=now, series=series, market_meta=market_meta
            )
        )

    # Detail sections use all tracked tiers (2+ wallets).
    signals_all = _signals_for_tier(all_signals, 2)

    summaries_by_tier = {
        str(min_w): _tier_summary(all_signals, min_w, label)
        for min_w, label in CONSENSUS_TYPES
    }
    summary = {
        **summaries_by_tier["2"],
        "label": "All consensus (2+ wallets)",
    }

    consensus_strength: list[dict[str, Any]] = []
    for min_wallets, label in CONSENSUS_TYPES:
        m = _aggregate_metrics(_signals_for_tier(all_signals, min_wallets), horizon="1h")
        consensus_strength.append({
            "consensus_type": label,
            "min_wallets": min_wallets,
            "tracking": True,
            **m,
        })

    categories: list[dict[str, Any]] = []
    by_cat: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for sig in signals_all:
        by_cat[sig["category"]].append(sig)
    for cat in sorted(by_cat.keys()):
        subset = by_cat[cat]
        m = _aggregate_metrics(subset, horizon="1h")
        categories.append({
            "category": cat,
            "best_hold": _best_hold(subset),
            **m,
        })
    categories.sort(
        key=lambda r: (
            -float(r.get("avg_return_pct") or -1e9),
            category_sort_key(str(r.get("category") or "")),
        )
    )

    holding_periods: list[dict[str, Any]] = []
    for horizon_sec, label in HOLD_HORIZONS:
        closed = [
            s
            for s in signals_all
            if s.get(f"pnl_{label}") is not None
            and now >= int(s.get("trade_ts") or 0) + horizon_sec
        ]
        pnls = [float(s[f"pnl_{label}"]) for s in closed if s.get(f"pnl_{label}") is not None]
        rets = [
            float(s[f"return_{label}_pct"])
            for s in closed
            if s.get(f"return_{label}_pct") is not None
        ]
        wins = sum(1 for p in pnls if p > 0)
        holding_periods.append({
            "hold_time": label,
            "closed": len(closed),
            "win_rate": round(wins / len(pnls), 4) if pnls else None,
            "avg_return_pct": round(sum(rets) / len(rets), 3) if rets else None,
            "total_pnl_usd": round(sum(pnls), 2) if pnls else None,
            "confidence": confidence_summary(len(closed)),
            "confidence_detail": confidence_detail(len(closed)),
        })

    score_bands: list[dict[str, Any]] = []
    by_band: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for sig in signals_all:
        band = sig.get("score_band")
        if band:
            by_band[band].append(sig)
    band_order = [b[2] for b in SCORE_BANDS]
    for band in band_order:
        subset = by_band.get(band, [])
        if not subset:
            continue
        m = _aggregate_metrics(subset, horizon="1h")
        score_bands.append({"score_band": band, **m})

    recent = sorted(signals_all, key=lambda s: s["created_ts"], reverse=True)[:40]

    cluster_groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for sig in signals_all:
        key = sig.get("wallet_cluster_key")
        if key:
            cluster_groups[key].append(sig)
    top_clusters: list[dict[str, Any]] = []
    for key, subset in cluster_groups.items():
        if len(subset) < 2:
            continue
        m = _aggregate_metrics(subset, horizon="1h")
        top_clusters.append({
            "cluster": key,
            "wallet_count": len(subset[0].get("wallets") or []),
            **m,
        })
    top_clusters.sort(key=lambda r: float(r.get("avg_return_pct") or -1e9), reverse=True)
    top_clusters = top_clusters[:15]

    best_hold_overall = _best_hold(signals_all)

    return {
        "summary": summary,
        "summaries_by_tier": summaries_by_tier,
        "live_cluster_min": CLUSTER_MIN_WALLETS,
        "best_hold_overall": best_hold_overall,
        "consensus_strength": consensus_strength,
        "categories": categories,
        "holding_periods": holding_periods,
        "score_bands": score_bands,
        "recent_signals": recent,
        "top_clusters": top_clusters,
    }
