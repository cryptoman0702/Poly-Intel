from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

SCHEMA = """
CREATE TABLE IF NOT EXISTS markets (
    market_id TEXT PRIMARY KEY,
    slug TEXT NOT NULL,
    title TEXT NOT NULL,
    category TEXT,
    outcomes TEXT NOT NULL,
    token_ids TEXT NOT NULL,
    volume REAL DEFAULT 0,
    liquidity REAL DEFAULT 0,
    end_date TEXT,
    status TEXT NOT NULL,
    condition_id TEXT,
    event_id TEXT,
    event_slug TEXT,
    polymarket_url TEXT,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_markets_slug ON markets(slug);
CREATE INDEX IF NOT EXISTS idx_markets_status ON markets(status);
CREATE INDEX IF NOT EXISTS idx_markets_condition ON markets(condition_id);

CREATE TABLE IF NOT EXISTS trades (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    transaction_hash TEXT NOT NULL,
    proxy_wallet TEXT NOT NULL,
    side TEXT NOT NULL,
    size REAL NOT NULL,
    price REAL NOT NULL,
    probability_pct REAL,
    volume_usd REAL NOT NULL,
    condition_id TEXT,
    market_id TEXT,
    slug TEXT,
    title TEXT,
    outcome TEXT,
    asset_id TEXT,
    event_slug TEXT,
    trader_name TEXT,
    source TEXT NOT NULL,
    trade_timestamp INTEGER NOT NULL,
    received_at TEXT NOT NULL,
    UNIQUE(transaction_hash, proxy_wallet, asset_id, trade_timestamp)
);

CREATE INDEX IF NOT EXISTS idx_trades_wallet ON trades(proxy_wallet);
CREATE INDEX IF NOT EXISTS idx_trades_wallet_ts ON trades(proxy_wallet, trade_timestamp);
CREATE INDEX IF NOT EXISTS idx_trades_volume ON trades(volume_usd DESC);
CREATE INDEX IF NOT EXISTS idx_trades_timestamp ON trades(trade_timestamp DESC);
CREATE INDEX IF NOT EXISTS idx_trades_slug ON trades(slug);
CREATE INDEX IF NOT EXISTS idx_trades_slug_ts ON trades(slug, trade_timestamp);

CREATE TABLE IF NOT EXISTS wallet_entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    trade_id INTEGER,
    wallet TEXT NOT NULL,
    market_key TEXT NOT NULL,
    slug TEXT,
    title TEXT,
    outcome TEXT,
    outcome_key TEXT NOT NULL,
    side TEXT NOT NULL,
    price_at_entry REAL NOT NULL,
    time_at_entry INTEGER NOT NULL,
    volume_usd REAL NOT NULL,
    transaction_hash TEXT,
    price_1h REAL,
    price_6h REAL,
    price_24h REAL,
    move_1h_pct REAL,
    move_6h_pct REAL,
    move_24h_pct REAL,
    computed_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_wallet_entries_wallet ON wallet_entries(wallet);
CREATE INDEX IF NOT EXISTS idx_wallet_entries_time ON wallet_entries(time_at_entry);
CREATE INDEX IF NOT EXISTS idx_wallet_entries_outcome ON wallet_entries(outcome_key);

CREATE TABLE IF NOT EXISTS wallet_scores (
    wallet TEXT PRIMARY KEY,
    score REAL NOT NULL,
    trade_count INTEGER NOT NULL,
    market_count INTEGER NOT NULL,
    round_trip_markets INTEGER NOT NULL DEFAULT 0,
    win_rate_raw REAL,
    win_rate_adjusted REAL,
    estimated_pnl_usd REAL NOT NULL DEFAULT 0,
    total_volume_usd REAL NOT NULL DEFAULT 0,
    largest_trade_usd REAL NOT NULL DEFAULT 0,
    avg_trade_size REAL NOT NULL DEFAULT 0,
    avg_move_pct REAL,
    entry_win_rate REAL,
    sample_size INTEGER NOT NULL DEFAULT 0,
    is_copyable INTEGER NOT NULL DEFAULT 0,
    top_category TEXT,
    last_trade_at INTEGER,
    display_name TEXT,
    breakdown_json TEXT NOT NULL,
    flags_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_wallet_scores_score ON wallet_scores(score DESC);

CREATE TABLE IF NOT EXISTS mirror_follow (
    wallet TEXT PRIMARY KEY,
    activated_at INTEGER NOT NULL,
    signal_score REAL,
    status TEXT NOT NULL DEFAULT 'active'
);

CREATE TABLE IF NOT EXISTS mirror_positions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    follow_wallet TEXT NOT NULL,
    outcome_key TEXT NOT NULL,
    slug TEXT,
    title TEXT,
    outcome TEXT,
    shares REAL NOT NULL,
    cost_basis_usd REAL NOT NULL,
    avg_entry_price REAL NOT NULL,
    mark_price REAL,
    unrealized_pnl_usd REAL,
    opened_at INTEGER NOT NULL,
    last_trade_ts INTEGER,
    created_at TEXT NOT NULL,
    updated_at TEXT,
    UNIQUE(follow_wallet, outcome_key)
);

CREATE INDEX IF NOT EXISTS idx_mirror_positions_wallet ON mirror_positions(follow_wallet);

CREATE TABLE IF NOT EXISTS mirror_ledger (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    follow_wallet TEXT NOT NULL,
    side TEXT NOT NULL,
    dedup_key TEXT NOT NULL UNIQUE,
    source_trade_id INTEGER,
    outcome_key TEXT NOT NULL,
    slug TEXT,
    title TEXT,
    outcome TEXT,
    price REAL NOT NULL,
    volume_usd REAL NOT NULL,
    shares REAL NOT NULL,
    trade_ts INTEGER NOT NULL,
    realized_pnl_usd REAL,
    price_15m REAL,
    price_30m REAL,
    price_1h REAL,
    pnl_15m REAL,
    pnl_30m REAL,
    pnl_1h REAL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_mirror_ledger_wallet ON mirror_ledger(follow_wallet, trade_ts DESC);

CREATE TABLE IF NOT EXISTS detected_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_type TEXT NOT NULL,
    dedup_key TEXT NOT NULL,
    slug TEXT,
    wallet TEXT,
    headline TEXT NOT NULL,
    detail TEXT NOT NULL,
    payload_json TEXT,
    created_ts INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_detected_events_dedup ON detected_events(dedup_key, created_ts DESC);
CREATE INDEX IF NOT EXISTS idx_detected_events_type ON detected_events(event_type, created_ts DESC);

CREATE TABLE IF NOT EXISTS sync_state (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class Database:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=30000")
        return conn

    def _ensure_indexes(self, conn: sqlite3.Connection) -> None:
        conn.executescript(
            """
            CREATE INDEX IF NOT EXISTS idx_trades_wallet_ts ON trades(proxy_wallet, trade_timestamp);
            CREATE INDEX IF NOT EXISTS idx_trades_slug_ts ON trades(slug, trade_timestamp);
            CREATE INDEX IF NOT EXISTS idx_wallet_entries_wallet_ts ON wallet_entries(wallet, time_at_entry);
            """
        )

    def _migrate(self, conn: sqlite3.Connection) -> None:
        cols = {row[1] for row in conn.execute("PRAGMA table_info(trades)").fetchall()}
        if "price" not in cols:
            conn.execute("ALTER TABLE trades ADD COLUMN price REAL NOT NULL DEFAULT 0")
        if "probability_pct" not in cols:
            conn.execute("ALTER TABLE trades ADD COLUMN probability_pct REAL")
        conn.execute(
            """
            UPDATE trades
            SET probability_pct = ROUND(price * 100, 2)
            WHERE probability_pct IS NULL AND price IS NOT NULL AND price >= 0 AND price <= 1
            """
        )
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        if "wallet_entries" not in tables:
            conn.executescript(
                """
                CREATE TABLE wallet_entries (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    trade_id INTEGER,
                    wallet TEXT NOT NULL,
                    market_key TEXT NOT NULL,
                    slug TEXT,
                    title TEXT,
                    outcome TEXT,
                    outcome_key TEXT NOT NULL,
                    side TEXT NOT NULL,
                    price_at_entry REAL NOT NULL,
                    time_at_entry INTEGER NOT NULL,
                    volume_usd REAL NOT NULL,
                    transaction_hash TEXT,
                    price_1h REAL,
                    price_6h REAL,
                    price_24h REAL,
                    move_1h_pct REAL,
                    move_6h_pct REAL,
                    move_24h_pct REAL,
                    computed_at TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_wallet_entries_wallet ON wallet_entries(wallet);
                CREATE INDEX IF NOT EXISTS idx_wallet_entries_time ON wallet_entries(time_at_entry);
                CREATE INDEX IF NOT EXISTS idx_wallet_entries_outcome ON wallet_entries(outcome_key);
                """
            )
        if "wallet_scores" not in tables:
            conn.executescript(
                """
                CREATE TABLE wallet_scores (
                    wallet TEXT PRIMARY KEY,
                    score REAL NOT NULL,
                    trade_count INTEGER NOT NULL,
                    market_count INTEGER NOT NULL,
                    round_trip_markets INTEGER NOT NULL DEFAULT 0,
                    win_rate_raw REAL,
                    win_rate_adjusted REAL,
                    estimated_pnl_usd REAL NOT NULL DEFAULT 0,
                    total_volume_usd REAL NOT NULL DEFAULT 0,
                    largest_trade_usd REAL NOT NULL DEFAULT 0,
                    avg_trade_size REAL NOT NULL DEFAULT 0,
                    avg_move_pct REAL,
                    entry_win_rate REAL,
                    sample_size INTEGER NOT NULL DEFAULT 0,
                    is_copyable INTEGER NOT NULL DEFAULT 0,
                    top_category TEXT,
                    last_trade_at INTEGER,
                    display_name TEXT,
                    breakdown_json TEXT NOT NULL,
                    flags_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_wallet_scores_score ON wallet_scores(score DESC);
                CREATE INDEX IF NOT EXISTS idx_wallet_scores_copyable
                    ON wallet_scores(is_copyable DESC, score DESC);
                """
            )
        score_cols = {row[1] for row in conn.execute("PRAGMA table_info(wallet_scores)").fetchall()}
        for col, ddl in (
            ("avg_trade_size", "ALTER TABLE wallet_scores ADD COLUMN avg_trade_size REAL NOT NULL DEFAULT 0"),
            ("avg_move_pct", "ALTER TABLE wallet_scores ADD COLUMN avg_move_pct REAL"),
            ("entry_win_rate", "ALTER TABLE wallet_scores ADD COLUMN entry_win_rate REAL"),
            ("sample_size", "ALTER TABLE wallet_scores ADD COLUMN sample_size INTEGER NOT NULL DEFAULT 0"),
            ("is_copyable", "ALTER TABLE wallet_scores ADD COLUMN is_copyable INTEGER NOT NULL DEFAULT 0"),
        ):
            if col not in score_cols:
                conn.execute(ddl)
        if "is_copyable" in {row[1] for row in conn.execute("PRAGMA table_info(wallet_scores)").fetchall()}:
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_wallet_scores_copyable
                ON wallet_scores(is_copyable DESC, score DESC)
                """
            )
        if "detected_events" not in tables:
            conn.executescript(
                """
                CREATE TABLE detected_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_type TEXT NOT NULL,
                    dedup_key TEXT NOT NULL,
                    slug TEXT,
                    wallet TEXT,
                    headline TEXT NOT NULL,
                    detail TEXT NOT NULL,
                    payload_json TEXT,
                    created_ts INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_detected_events_dedup
                    ON detected_events(dedup_key, created_ts DESC);
                CREATE INDEX IF NOT EXISTS idx_detected_events_type
                    ON detected_events(event_type, created_ts DESC);
                """
            )
        if "mirror_follow" not in tables:
            conn.executescript(
                """
                CREATE TABLE mirror_follow (
                    wallet TEXT PRIMARY KEY,
                    activated_at INTEGER NOT NULL,
                    signal_score REAL,
                    status TEXT NOT NULL DEFAULT 'active'
                );
                CREATE TABLE mirror_positions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    follow_wallet TEXT NOT NULL,
                    outcome_key TEXT NOT NULL,
                    slug TEXT,
                    title TEXT,
                    outcome TEXT,
                    shares REAL NOT NULL,
                    cost_basis_usd REAL NOT NULL,
                    avg_entry_price REAL NOT NULL,
                    mark_price REAL,
                    unrealized_pnl_usd REAL,
                    opened_at INTEGER NOT NULL,
                    last_trade_ts INTEGER,
                    created_at TEXT NOT NULL,
                    updated_at TEXT,
                    UNIQUE(follow_wallet, outcome_key)
                );
                CREATE INDEX IF NOT EXISTS idx_mirror_positions_wallet
                    ON mirror_positions(follow_wallet);
                CREATE TABLE mirror_ledger (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    follow_wallet TEXT NOT NULL,
                    side TEXT NOT NULL,
                    dedup_key TEXT NOT NULL UNIQUE,
                    source_trade_id INTEGER,
                    outcome_key TEXT NOT NULL,
                    slug TEXT,
                    title TEXT,
                    outcome TEXT,
                    price REAL NOT NULL,
                    volume_usd REAL NOT NULL,
                    shares REAL NOT NULL,
                    trade_ts INTEGER NOT NULL,
                    realized_pnl_usd REAL,
                    price_15m REAL,
                    price_30m REAL,
                    price_1h REAL,
                    pnl_15m REAL,
                    pnl_30m REAL,
                    pnl_1h REAL,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_mirror_ledger_wallet
                    ON mirror_ledger(follow_wallet, trade_ts DESC);
                """
            )
        if "mirror_ledger" in tables:
            ml_cols = {r[1] for r in conn.execute("PRAGMA table_info(mirror_ledger)").fetchall()}
            for col in ("price_15m", "price_30m", "price_1h", "pnl_15m", "pnl_30m", "pnl_1h"):
                if col not in ml_cols:
                    conn.execute(f"ALTER TABLE mirror_ledger ADD COLUMN {col} REAL")

        market_cols = {r[1] for r in conn.execute("PRAGMA table_info(markets)").fetchall()}
        for col in ("event_slug", "polymarket_url"):
            if col not in market_cols:
                conn.execute(f"ALTER TABLE markets ADD COLUMN {col} TEXT")
        if "event_urls" not in tables:
            conn.executescript(
                """
                CREATE TABLE event_urls (
                    event_slug TEXT PRIMARY KEY,
                    polymarket_url TEXT NOT NULL,
                    end_date TEXT,
                    updated_at TEXT NOT NULL
                );
                """
            )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_markets_event_id ON markets(event_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_markets_event_slug ON markets(event_slug)")

    def init_schema(self) -> None:
        with self.connect() as conn:
            conn.executescript(SCHEMA)
            self._migrate(conn)
            self._ensure_indexes(conn)
            conn.commit()

    @contextmanager
    def session(self) -> Iterator[sqlite3.Connection]:
        conn = self.connect()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def upsert_market(
        self,
        conn: sqlite3.Connection,
        *,
        market_id: str,
        slug: str,
        title: str,
        category: str | None,
        outcomes: list[str],
        token_ids: list[str],
        volume: float,
        liquidity: float,
        end_date: str | None,
        status: str,
        condition_id: str | None,
        event_id: str | None,
        event_slug: str | None = None,
        polymarket_url: str | None = None,
    ) -> None:
        conn.execute(
            """
            INSERT INTO markets (
                market_id, slug, title, category, outcomes, token_ids,
                volume, liquidity, end_date, status, condition_id, event_id,
                event_slug, polymarket_url, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(market_id) DO UPDATE SET
                slug=excluded.slug,
                title=excluded.title,
                category=excluded.category,
                outcomes=excluded.outcomes,
                token_ids=excluded.token_ids,
                volume=excluded.volume,
                liquidity=excluded.liquidity,
                end_date=excluded.end_date,
                status=excluded.status,
                condition_id=excluded.condition_id,
                event_id=excluded.event_id,
                event_slug=excluded.event_slug,
                polymarket_url=excluded.polymarket_url,
                updated_at=excluded.updated_at
            """,
            (
                market_id,
                slug,
                title,
                category,
                json.dumps(outcomes),
                json.dumps(token_ids),
                volume,
                liquidity,
                end_date,
                status,
                condition_id,
                event_id,
                event_slug,
                polymarket_url,
                utc_now_iso(),
            ),
        )

    def insert_trade(self, conn: sqlite3.Connection, trade: dict[str, Any]) -> int | None:
        """Insert trade; returns new row id, or None if duplicate."""
        cur = conn.execute(
            """
            INSERT OR IGNORE INTO trades (
                transaction_hash, proxy_wallet, side, size, price, probability_pct,
                volume_usd, condition_id, market_id, slug, title, outcome, asset_id,
                event_slug, trader_name, source, trade_timestamp, received_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                trade["transaction_hash"],
                trade["proxy_wallet"].lower(),
                trade["side"],
                trade["size"],
                trade.get("price", 0),
                trade.get("probability_pct"),
                trade["volume_usd"],
                trade.get("condition_id"),
                trade.get("market_id"),
                trade.get("slug"),
                trade.get("title"),
                trade.get("outcome"),
                trade.get("asset_id"),
                trade.get("event_slug"),
                trade.get("trader_name"),
                trade["source"],
                trade["trade_timestamp"],
                utc_now_iso(),
            ),
        )
        if cur.rowcount <= 0:
            return None
        row = conn.execute("SELECT last_insert_rowid() AS id").fetchone()
        return int(row["id"]) if row else None

    def get_state(self, conn: sqlite3.Connection, key: str) -> str | None:
        row = conn.execute("SELECT value FROM sync_state WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else None

    def set_state(self, conn: sqlite3.Connection, key: str, value: str) -> None:
        conn.execute(
            """
            INSERT INTO sync_state (key, value) VALUES (?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value
            """,
            (key, value),
        )

    def active_token_ids(self, conn: sqlite3.Connection) -> list[str]:
        rows = conn.execute(
            "SELECT token_ids FROM markets WHERE status = 'active'"
        ).fetchall()
        ids: list[str] = []
        for row in rows:
            for tid in json.loads(row["token_ids"]):
                ids.append(tid)
        return ids
