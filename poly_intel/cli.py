from __future__ import annotations

import argparse
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

from poly_intel.config import DEFAULT_DB_PATH, DEFAULT_MIN_VOLUME_USD
from poly_intel.db import Database
from poly_intel.markets.sync import sync_markets
from poly_intel.queries import list_markets, list_trades, list_wallets, stats
from poly_intel.alerts.telegram import TelegramNotifier
from poly_intel.trades.monitor import TradeMonitor


def _telegram_flag(args: argparse.Namespace) -> bool:
    return not getattr(args, "no_telegram", False)


def _setup_logging(verbose: bool) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )


def _fmt_ts(ts: int | None) -> str:
    if not ts:
        return "—"
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def cmd_sync(args: argparse.Namespace) -> int:
    db = Database(args.db)
    counts = sync_markets(db, active_only=not args.all)
    total = counts["events"] + counts["markets_endpoint"]
    print(f"Synced {total} markets to {args.db}")
    return 0


def cmd_markets(args: argparse.Namespace) -> int:
    db = Database(args.db)
    rows = list_markets(db, status=args.status, limit=args.limit)
    if not rows:
        print("No markets found. Run: python -m poly_intel sync")
        return 0
    for r in rows:
        print(
            f"{r['market_id']:>8}  ${r['volume']:>12,.0f}  {r['status']:<8}  "
            f"{r['slug'][:50]}"
        )
    return 0


def cmd_trades(args: argparse.Namespace) -> int:
    db = Database(args.db)
    rows = list_trades(
        db,
        wallet=args.wallet,
        min_volume=args.min_volume,
        limit=args.limit,
    )
    if not rows:
        print("No trades recorded yet.")
        return 0
    for r in rows:
        prob = r["probability_pct"]
        if prob is None and r["price"] is not None:
            prob = float(r["price"]) * 100
        prob_s = f"  {prob:5.1f}%" if prob is not None else ""
        print(
            f"{_fmt_ts(r['trade_timestamp'])}  ${r['volume_usd']:>10,.2f}{prob_s}  "
            f"{r['side']:<4}  {r['proxy_wallet'][:12]}…  "
            f"{(r['title'] or r['slug'] or '')[:40]}"
        )
    return 0


def cmd_smart_wallets(args: argparse.Namespace) -> int:
    from poly_intel.queries import ensure_wallet_scores, list_smart_wallets

    db = Database(args.db)
    ensure_wallet_scores(db, force=getattr(args, "force", False))
    rows = list_smart_wallets(
        db, limit=args.limit, copyable_only=getattr(args, "copyable_only", False)
    )
    if not rows:
        print("No scored wallets yet. Run monitor to collect trades.")
        return 0
    print(
        f"{'Rank':>4}  {'Score':>5}  {'Trades':>6}  {'Sample':>6}  {'AvgMv':>6}  "
        f"{'WR':>6}  {'Copy':>4}  Wallet"
    )
    for i, r in enumerate(rows, 1):
        wr = r["entry_win_rate"] if r["entry_win_rate"] is not None else r["win_rate_adjusted"]
        wr_s = f"{wr * 100:5.1f}%" if wr is not None else "    —"
        mv = r["avg_move_pct"]
        mv_s = f"{mv:+5.1f}%" if mv is not None else "     —"
        copy = "yes" if r["is_copyable"] else "—"
        print(
            f"{i:>4}  {r['score']:>5.1f}  {r['trade_count']:>6}  {r['sample_size']:>6}  "
            f"{mv_s}  {wr_s}  {copy:>4}  {r['wallet']}"
        )
    return 0


def cmd_leaderboard(args: argparse.Namespace) -> int:
    from poly_intel.wallets.leaderboard import leaderboard_row_to_dict, list_wallet_leaderboard

    db = Database(args.db)
    order = args.sort
    rows = list_wallet_leaderboard(db, order_by=order, limit=args.limit)
    if not rows:
        print("No wallets yet. Run monitor to collect trades.")
        return 0
    print(
        f"{'Rank':>4}  {'Trades':>6}  {'Volume':>12}  {'Mkts':>5}  "
        f"{'Avg size':>10}  {'Last seen':>20}  Wallet"
    )
    for i, r in enumerate(rows, 1):
        d = leaderboard_row_to_dict(r)
        print(
            f"{i:>4}  {d['trade_count']:>6}  ${d['total_volume']:>11,.0f}  "
            f"{d['markets_traded']:>5}  ${d['avg_trade_size']:>9,.0f}  "
            f"{_fmt_ts(d['last_seen']):>20}  {d['wallet']}"
        )
    return 0


def cmd_wallets(args: argparse.Namespace) -> int:
    db = Database(args.db)
    rows = list_wallets(db, min_volume=args.min_volume, limit=args.limit)
    if not rows:
        print("No wallet aggregates yet.")
        return 0
    for r in rows:
        name = f" ({r['display_name']})" if r["display_name"] else ""
        print(
            f"{r['wallet']}  trades={r['trade_count']:>4}  "
            f"vol=${r['total_volume']:,.0f}  max=${r['largest_trade']:,.0f}"
            f"{name}"
        )
    return 0


def cmd_stats(args: argparse.Namespace) -> int:
    db = Database(args.db)
    s = stats(db)
    print("Markets:", s["markets_by_status"])
    print(f"Trades: {s['trades']}  Wallets: {s['wallets']}  Volume: ${s['trade_volume_usd']:,.0f}")
    return 0


def cmd_dashboard(args: argparse.Namespace) -> int:
    from poly_intel.dashboard import create_app

    app = create_app(args.db)
    print(f"Dashboard: http://{args.host}:{args.port}/")
    app.run(host=args.host, port=args.port, debug=args.debug, threaded=True)
    return 0


def cmd_telegram_test(args: argparse.Namespace) -> int:
    db = Database(args.db)
    notifier = TelegramNotifier.from_env(db)
    if not notifier:
        print(
            "Telegram not configured. Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID "
            "(see .env.example)."
        )
        return 1
    if notifier.send_test():
        print("Test message sent.")
        return 0
    print("Failed to send test message. Check token, chat id, and bot permissions.")
    return 1


def cmd_monitor(args: argparse.Namespace) -> int:
    db = Database(args.db)
    monitor = TradeMonitor(
        db,
        min_volume_usd=args.min_volume,
        enable_data_api_poll=not args.rtds_only,
        quiet=getattr(args, "quiet", False),
        enable_telegram=_telegram_flag(args),
    )
    tg = "on" if monitor.telegram else "off"
    print(
        f"Monitoring trades >= ${args.min_volume:,.0f}  (db: {args.db})\n"
        f"Telegram alerts: {tg}\n"
        "Press Ctrl+C to stop.\n"
    )
    try:
        monitor.run()
    except KeyboardInterrupt:
        print("\nStopped.")
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    """Start trade monitor (background) and web dashboard (foreground)."""
    from poly_intel.dashboard import create_app

    db = Database(args.db)
    monitor = TradeMonitor(
        db,
        min_volume_usd=args.min_volume,
        enable_data_api_poll=not args.rtds_only,
        quiet=not args.verbose_trades,
        enable_telegram=_telegram_flag(args),
    )
    monitor.run_in_background()

    url = f"http://{args.host}:{args.port}/"
    tg = "on" if monitor.telegram else "off"
    print(f"Poly-Intel running (db: {args.db})")
    print(f"  Dashboard:  {url}")
    print(f"  Monitor:    trades >= ${args.min_volume:,.0f} (background)")
    print(f"  Telegram:   {tg}")
    print("Press Ctrl+C to stop both.\n")

    app = create_app(args.db)
    try:
        app.run(host=args.host, port=args.port, debug=args.debug, threaded=True)
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        monitor._stop.set()
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="poly_intel",
        description="Polymarket market sync and real-time large-trade monitor",
    )
    parser.add_argument("-v", "--verbose", action="store_true")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)

    sub = parser.add_subparsers(dest="command", required=True)

    p_sync = sub.add_parser("sync", help="Fetch events/markets from Gamma API")
    p_sync.add_argument("--all", action="store_true", help="Include closed markets")
    p_sync.set_defaults(func=cmd_sync)

    p_markets = sub.add_parser("markets", help="List stored markets")
    p_markets.add_argument("--status", default="active")
    p_markets.add_argument("--limit", type=int, default=30)
    p_markets.set_defaults(func=cmd_markets)

    p_mon = sub.add_parser("monitor", help="Sync markets + stream large trades")
    p_mon.add_argument(
        "--min-volume",
        type=float,
        default=DEFAULT_MIN_VOLUME_USD,
        help="Minimum trade notional in USD (default: 1000)",
    )
    p_mon.add_argument(
        "--rtds-only",
        action="store_true",
        help="Only use RTDS WebSocket (skip data-api poller)",
    )
    p_mon.add_argument(
        "--no-telegram",
        action="store_true",
        help="Disable Telegram trade alerts",
    )
    p_mon.set_defaults(func=cmd_monitor)

    p_trades = sub.add_parser("trades", help="List stored large trades")
    p_trades.add_argument("--wallet", help="Filter by proxy wallet address")
    p_trades.add_argument("--min-volume", type=float, default=None)
    p_trades.add_argument("--limit", type=int, default=50)
    p_trades.set_defaults(func=cmd_trades)

    p_wallets = sub.add_parser("wallets", help="Aggregate trades by wallet")
    p_wallets.add_argument("--min-volume", type=float, default=None)
    p_wallets.add_argument("--limit", type=int, default=30)
    p_wallets.set_defaults(func=cmd_wallets)

    p_smart = sub.add_parser("smart-wallets", help="Rank wallets by entry-based score")
    p_smart.add_argument("--limit", type=int, default=30)
    p_smart.add_argument("--copyable-only", action="store_true", help="Only copyable wallets")
    p_smart.add_argument("--force", action="store_true", help="Recompute scores now")
    p_smart.set_defaults(func=cmd_smart_wallets)

    p_lb = sub.add_parser("leaderboard", help="Top wallets by volume, trades, or avg size")
    p_lb.add_argument(
        "--sort",
        choices=("volume", "trade_count", "avg_size"),
        default="volume",
        help="Ranking column (default: volume)",
    )
    p_lb.add_argument("--limit", type=int, default=100)
    p_lb.set_defaults(func=cmd_leaderboard)

    p_stats = sub.add_parser("stats", help="Database summary")
    p_stats.set_defaults(func=cmd_stats)

    p_dash = sub.add_parser("dashboard", help="Web UI for markets, trades, and wallets")
    p_dash.add_argument("--host", default="127.0.0.1")
    p_dash.add_argument("--port", type=int, default=5050)
    p_dash.add_argument("--debug", action="store_true")
    p_dash.set_defaults(func=cmd_dashboard)

    p_run = sub.add_parser(
        "run",
        help="Monitor + dashboard together (recommended)",
    )
    p_run.add_argument(
        "--min-volume",
        type=float,
        default=DEFAULT_MIN_VOLUME_USD,
        help="Minimum trade notional in USD (default: 1000)",
    )
    p_run.add_argument(
        "--rtds-only",
        action="store_true",
        help="Only use RTDS WebSocket (skip data-api poller)",
    )
    p_run.add_argument(
        "--verbose-trades",
        action="store_true",
        help="Also print large trades to the console",
    )
    p_run.add_argument("--host", default="127.0.0.1")
    p_run.add_argument("--port", type=int, default=5050)
    p_run.add_argument("--debug", action="store_true")
    p_run.add_argument(
        "--no-telegram",
        action="store_true",
        help="Disable Telegram trade alerts",
    )
    p_run.set_defaults(func=cmd_run)

    p_tg = sub.add_parser("telegram-test", help="Send a test Telegram alert")
    p_tg.set_defaults(func=cmd_telegram_test)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    _setup_logging(args.verbose)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
