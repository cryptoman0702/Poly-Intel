from __future__ import annotations

import json
import math
import time
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from typing import Any

from poly_intel.config import COPYABLE_MIN_TRADES, COPYABLE_MIN_SAMPLE
from poly_intel.db import Database, utc_now_iso
from poly_intel.wallets.aggregate import global_slug_price_series, load_wallet_trade_groups
from poly_intel.wallets.entries import batch_wallet_entry_stats, prepare_entries


@dataclass
class ScoreBreakdown:
    avg_move: float = 0.0
    entry_win_rate: float = 0.0
    depth: float = 0.0
    sample: float = 0.0
    consistency: float = 0.0
    profitable_markets: float = 0.0
    volume: float = 0.0
    lucky_trade_penalty: float = 0.0
    low_sample_penalty: float = 0.0
    wash_penalty: float = 0.0
    volume_only_penalty: float = 0.0

    @property
    def total_positive(self) -> float:
        return (
            self.avg_move
            + self.entry_win_rate
            + self.depth
            + self.sample
            + self.consistency
            + self.profitable_markets
            + self.volume
        )

    @property
    def total_penalty(self) -> float:
        return (
            self.lucky_trade_penalty
            + self.low_sample_penalty
            + self.wash_penalty
            + self.volume_only_penalty
        )

    @property
    def score(self) -> float:
        return max(0.0, self.total_positive - self.total_penalty)


@dataclass
class WalletScoreResult:
    wallet: str
    score: float
    trade_count: int
    market_count: int
    round_trip_markets: int
    win_rate_raw: float | None
    win_rate_adjusted: float | None
    estimated_pnl_usd: float
    total_volume_usd: float
    largest_trade_usd: float
    avg_trade_size: float
    avg_move_pct: float | None
    entry_win_rate: float | None
    sample_size: int
    is_copyable: bool
    top_category: str | None
    last_trade_at: int | None
    display_name: str | None
    breakdown: ScoreBreakdown = field(default_factory=ScoreBreakdown)
    flags: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["breakdown"] = asdict(self.breakdown)
        return d


def _market_key(t: dict[str, Any]) -> str:
    return (t.get("condition_id") or t.get("slug") or "unknown").lower()


def _outcome_key(t: dict[str, Any]) -> str:
    return (t.get("outcome") or "").lower()


def _estimate_market_pnl(trades: list[dict[str, Any]]) -> dict[str, float]:
    pnl: dict[str, float] = defaultdict(float)
    for t in trades:
        key = _market_key(t)
        vol = float(t.get("volume_usd") or 0)
        if t["side"] == "BUY":
            pnl[key] -= vol
        elif t["side"] == "SELL":
            pnl[key] += vol
    return dict(pnl)


def _round_trip_wins(trades: list[dict[str, Any]]) -> tuple[int, int]:
    buckets: dict[str, dict[str, list[dict[str, Any]]]] = defaultdict(lambda: defaultdict(list))
    for t in trades:
        buckets[_market_key(t)][_outcome_key(t)].append(t)

    wins = losses = 0
    for market_trades in buckets.values():
        for outcome_trades in market_trades.values():
            buys = [t for t in outcome_trades if t["side"] == "BUY"]
            sells = [t for t in outcome_trades if t["side"] == "SELL"]
            if not buys or not sells:
                continue
            buy_cost = sum(float(t["volume_usd"]) for t in buys)
            sell_proc = sum(float(t["volume_usd"]) for t in sells)
            if buy_cost <= 0:
                continue
            avg_buy = sum(float(t["price"]) * float(t["volume_usd"]) for t in buys) / buy_cost
            avg_sell = sum(float(t["price"]) * float(t["volume_usd"]) for t in sells) / sell_proc
            if avg_sell > avg_buy * 1.01:
                wins += 1
            elif avg_sell < avg_buy * 0.99:
                losses += 1
    return wins, losses


def _category_concentration(trades: list[dict[str, Any]]) -> tuple[float, str | None]:
    counts: dict[str, float] = defaultdict(float)
    for t in trades:
        cat = (t.get("category") or "").split(",")[0].strip() or "Unknown"
        counts[cat] += float(t.get("volume_usd") or 1)
    if not counts:
        return 0.0, None
    top_cat = max(counts, key=counts.get)
    total = sum(counts.values())
    return counts[top_cat] / total, top_cat


def _wash_penalty(trades: list[dict[str, Any]]) -> tuple[float, list[str]]:
    flags: list[str] = []
    buckets: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for t in trades:
        buckets[(_market_key(t), _outcome_key(t))].append(t)

    for group in buckets.values():
        if len(group) < 4:
            continue
        ordered = sorted(group, key=lambda x: x["trade_timestamp"])
        rapid_flips = 0
        for i in range(1, len(ordered)):
            if (
                ordered[i]["side"] != ordered[i - 1]["side"]
                and int(ordered[i]["trade_timestamp"]) - int(ordered[i - 1]["trade_timestamp"]) < 300
            ):
                rapid_flips += 1
        buys = sum(float(t["volume_usd"]) for t in group if t["side"] == "BUY")
        sells = sum(float(t["volume_usd"]) for t in group if t["side"] == "SELL")
        if rapid_flips >= 2:
            flags.append("rapid_flip")
            return 30.0, flags
        if buys > 0 and sells > 0 and len(group) >= 6:
            imbalance = abs(buys - sells) / max(buys, sells)
            if imbalance < 0.05:
                flags.append("balanced_churn")
                return 30.0, flags

    tx_counts: dict[str, int] = defaultdict(int)
    for t in trades:
        tx = t.get("transaction_hash") or ""
        if tx:
            tx_counts[tx] += 1
    if any(c >= 4 for c in tx_counts.values()):
        flags.append("tx_burst")
        return 30.0, flags

    return 0.0, flags


def score_wallet(
    wallet: str,
    trades: list[dict[str, Any]],
    slug_series: dict[str, list[tuple[int, float]]],
    volume_percentile: float,
    entry_stats: dict[str, Any],
) -> WalletScoreResult:
    bd = ScoreBreakdown()
    flags: list[str] = []

    trade_count = len(trades)
    market_pnls = _estimate_market_pnl(trades)
    market_count = len(market_pnls)
    estimated_pnl = sum(market_pnls.values())
    total_volume = sum(float(t.get("volume_usd") or 0) for t in trades)
    avg_trade_size = total_volume / trade_count if trade_count else 0.0
    largest = max((float(t.get("volume_usd") or 0) for t in trades), default=0.0)
    last_ts = max((int(t["trade_timestamp"]) for t in trades), default=None)
    display_name = next((t.get("trader_name") for t in reversed(trades) if t.get("trader_name")), None)

    wins, losses = _round_trip_wins(trades)
    round_trips = wins + losses
    win_rate_raw = wins / round_trips if round_trips else None
    win_rate_adj = (wins + 3) / (round_trips + 6) if round_trips else None

    avg_move = entry_stats.get("avg_move_pct")
    entry_wr = entry_stats.get("entry_win_rate")
    sample_size = int(entry_stats.get("sample_size") or 0)
    move_std = entry_stats.get("move_std")

    # Entry-based score (primary when we have forward prices)
    if avg_move is not None and entry_wr is not None and entry_stats.get("entry_count", 0) >= 5:
        bd.avg_move = min(40.0, max(0.0, (avg_move + 1.0) * 10.0))
        bd.entry_win_rate = min(35.0, entry_wr * 35.0)
        bd.depth = min(15.0, trade_count / max(COPYABLE_MIN_TRADES, 1) * 15.0)
        bd.sample = min(10.0, sample_size / max(COPYABLE_MIN_SAMPLE, 1) * 10.0)
        if move_std is not None and move_std < 8.0 and entry_wr >= 0.55:
            bd.consistency = 8.0
        elif move_std is not None and move_std > 15.0:
            flags.append("erratic_moves")

    if market_count > 0:
        breadth = min(1.0, market_count / 8.0)
        profit_ratio = sum(1 for p in market_pnls.values() if p > 0) / market_count
        pnl_factor = min(1.0, max(0.0, estimated_pnl / max(total_volume * 0.05, 1000)))
        bd.profitable_markets = 10.0 * breadth * (0.5 * profit_ratio + 0.5 * pnl_factor)

    bd.volume = 5.0 * volume_percentile

    if trade_count <= 3 and total_volume > 0 and largest / total_volume > 0.75:
        bd.lucky_trade_penalty = 25.0
        flags.append("lucky_trade")

    if trade_count < 10:
        bd.low_sample_penalty = 20.0
        flags.append("low_sample")
    elif trade_count < 30:
        bd.low_sample_penalty = 10.0 * (1.0 - (trade_count - 10) / 20.0)
        flags.append("limited_sample")

    if sample_size < 5 and entry_stats.get("entry_count", 0) > 0:
        bd.low_sample_penalty = max(bd.low_sample_penalty, 15.0)
        flags.append("few_forward_prices")

    wash, wash_flags = _wash_penalty(trades)
    bd.wash_penalty = wash
    flags.extend(wash_flags)

    if avg_move is not None and avg_move <= 0 and total_volume > 500_000:
        bd.volume_only_penalty = 15.0
        flags.append("volume_only")

    if entry_wr is not None and entry_wr > 0.7 and sample_size < 15:
        flags.append("high_wr_low_n")

    _, top_cat = _category_concentration(trades)

    is_copyable = (
        trade_count >= COPYABLE_MIN_TRADES
        and sample_size >= COPYABLE_MIN_SAMPLE
        and avg_move is not None
        and avg_move > 0.3
        and entry_wr is not None
        and entry_wr >= 0.52
        and "lucky_trade" not in flags
        and bd.wash_penalty == 0
        and bd.volume_only_penalty == 0
        and "erratic_moves" not in flags
    )
    if is_copyable:
        flags.append("copyable")

    final_wr = entry_wr if entry_wr is not None else win_rate_adj

    return WalletScoreResult(
        wallet=wallet,
        score=round(bd.score, 1),
        trade_count=trade_count,
        market_count=market_count,
        round_trip_markets=round_trips,
        win_rate_raw=round(win_rate_raw, 3) if win_rate_raw is not None else None,
        win_rate_adjusted=round(final_wr, 3) if final_wr is not None else None,
        estimated_pnl_usd=round(estimated_pnl, 2),
        total_volume_usd=round(total_volume, 2),
        largest_trade_usd=round(largest, 2),
        avg_trade_size=round(avg_trade_size, 2),
        avg_move_pct=avg_move,
        entry_win_rate=entry_wr,
        sample_size=sample_size,
        is_copyable=is_copyable,
        top_category=top_cat,
        last_trade_at=last_ts,
        display_name=display_name,
        breakdown=bd,
        flags=flags,
    )


def _volume_percentiles(groups: dict[str, list[dict[str, Any]]]) -> dict[str, float]:
    totals = {
        w: sum(float(t.get("volume_usd") or 0) for t in trades)
        for w, trades in groups.items()
    }
    if not totals:
        return {}
    logs = {w: math.log1p(v) for w, v in totals.items()}
    max_log = max(logs.values()) or 1.0
    return {w: logs[w] / max_log for w in logs}


def compute_wallet_scores(db: Database, *, min_trades: int = 2) -> list[WalletScoreResult]:
    prepare_entries(db, full=True)
    groups = load_wallet_trade_groups(db)
    slug_series = global_slug_price_series(db)
    percentiles = _volume_percentiles(groups)
    all_entry_stats = batch_wallet_entry_stats(db)

    results: list[WalletScoreResult] = []
    for wallet, trades in groups.items():
        if len(trades) < min_trades:
            continue
        entry_stats = all_entry_stats.get(
            wallet,
            {
                "entry_count": 0,
                "sample_size": 0,
                "avg_move_pct": None,
                "entry_win_rate": None,
                "move_std": None,
            },
        )
        results.append(
            score_wallet(
                wallet,
                trades,
                slug_series,
                percentiles.get(wallet, 0.0),
                entry_stats,
            )
        )

    results.sort(
        key=lambda r: (-int(r.is_copyable), -r.score, -r.trade_count, -r.total_volume_usd)
    )
    return results


def persist_wallet_scores(db: Database, results: list[WalletScoreResult]) -> None:
    db.init_schema()
    with db.session() as conn:
        conn.execute("DELETE FROM wallet_scores")
        for r in results:
            conn.execute(
                """
                INSERT INTO wallet_scores (
                    wallet, score, trade_count, market_count, round_trip_markets,
                    win_rate_raw, win_rate_adjusted, estimated_pnl_usd, total_volume_usd,
                    largest_trade_usd, avg_trade_size, avg_move_pct, entry_win_rate,
                    sample_size, is_copyable, top_category, last_trade_at, display_name,
                    breakdown_json, flags_json, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    r.wallet,
                    r.score,
                    r.trade_count,
                    r.market_count,
                    r.round_trip_markets,
                    r.win_rate_raw,
                    r.win_rate_adjusted,
                    r.estimated_pnl_usd,
                    r.total_volume_usd,
                    r.largest_trade_usd,
                    r.avg_trade_size,
                    r.avg_move_pct,
                    r.entry_win_rate,
                    r.sample_size,
                    1 if r.is_copyable else 0,
                    r.top_category,
                    r.last_trade_at,
                    r.display_name,
                    json.dumps(asdict(r.breakdown)),
                    json.dumps(r.flags),
                    utc_now_iso(),
                ),
            )
        db.set_state(conn, "last_wallet_scores_at", utc_now_iso())
        db.set_state(conn, "last_wallet_scores_recompute_ts", str(time.time()))


def recompute_and_store(db: Database) -> list[WalletScoreResult]:
    from poly_intel.wallets.scoring_ops import mark_scores_synced

    results = compute_wallet_scores(db)
    persist_wallet_scores(db, results)
    mark_scores_synced(db)
    return results
