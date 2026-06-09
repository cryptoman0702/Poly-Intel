from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

from poly_intel.markets.urls import resolve_polymarket_url

if TYPE_CHECKING:
    from poly_intel.db import Database


def parse_end_date_ts(end_date: str | None) -> int | None:
    if not end_date:
        return None
    raw = str(end_date).strip()
    if not raw:
        return None
    try:
        if raw.endswith("Z"):
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        else:
            dt = datetime.fromisoformat(raw)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
        return int(dt.timestamp())
    except ValueError:
        return None


def _format_duration(seconds: int) -> str:
    seconds = max(0, int(seconds))
    days, rem = divmod(seconds, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, _ = divmod(rem, 60)
    parts: list[str] = []
    if days:
        parts.append(f"{days}d")
    if hours:
        parts.append(f"{hours}h")
    if not days and minutes:
        parts.append(f"{minutes}m")
    if not parts:
        parts.append("under 1m")
    return " ".join(parts)


def format_closes_in(end_date: str | None, *, now: int | None = None) -> str | None:
    """Human-readable time until market end from now."""
    end_ts = parse_end_date_ts(end_date)
    if end_ts is None:
        return None
    now = now if now is not None else int(time.time())
    delta = end_ts - now
    end_label = datetime.fromtimestamp(end_ts, tz=timezone.utc).strftime("%b %d, %Y %H:%M UTC")
    if delta <= 0:
        return f"closed {_format_duration(-delta)} ago ({end_label})"
    return f"closes in {_format_duration(delta)} ({end_label})"


def _lookup_market_meta(
    db: Database | None,
    *,
    slug: str | None = None,
    condition_id: str | None = None,
    event_slug: str | None = None,
) -> dict[str, Any] | None:
    if db is None:
        return None
    with db.connect() as conn:
        if condition_id:
            row = conn.execute(
                """
                SELECT slug, end_date, status, title, event_id, event_slug, polymarket_url
                FROM markets WHERE LOWER(condition_id) = ? LIMIT 1
                """,
                (condition_id.lower(),),
            ).fetchone()
            if row:
                return dict(row)
        if slug:
            row = conn.execute(
                """
                SELECT slug, end_date, status, title, event_id, event_slug, polymarket_url
                FROM markets WHERE LOWER(slug) = ? LIMIT 1
                """,
                (slug.lower(),),
            ).fetchone()
            if row:
                return dict(row)
        if event_slug:
            row = conn.execute(
                """
                SELECT slug, end_date, status, title, event_id, event_slug, polymarket_url
                FROM markets
                WHERE LOWER(event_slug) = ?
                ORDER BY CASE WHEN polymarket_url IS NOT NULL AND polymarket_url != '' THEN 0 ELSE 1 END,
                         volume DESC
                LIMIT 1
                """,
                (event_slug.lower(),),
            ).fetchone()
            if row:
                return dict(row)
            cached = conn.execute(
                "SELECT end_date FROM event_urls WHERE event_slug = ? LIMIT 1",
                (event_slug,),
            ).fetchone()
            if cached:
                return {"end_date": cached["end_date"]}
    return None


def market_context_for_alert(
    db: Database | None,
    *,
    slug: str | None = None,
    trade: dict[str, Any] | None = None,
) -> dict[str, Any]:
    trade = trade or {}
    market_slug = slug or trade.get("slug")
    event_slug = (trade.get("event_slug") or "").strip() or None
    row = _lookup_market_meta(
        db,
        slug=market_slug,
        condition_id=trade.get("condition_id"),
        event_slug=event_slug,
    )
    if row and not event_slug:
        event_slug = row.get("event_slug")

    url = resolve_polymarket_url(
        db,
        slug=market_slug,
        event_slug=event_slug,
        condition_id=trade.get("condition_id"),
        event_id=(row or {}).get("event_id"),
    )
    end_date = (row or {}).get("end_date")
    if not end_date and db is not None and event_slug:
        with db.connect() as conn:
            cached = conn.execute(
                "SELECT end_date FROM event_urls WHERE event_slug = ? LIMIT 1",
                (event_slug,),
            ).fetchone()
            if cached:
                end_date = cached["end_date"]
    closes_in = format_closes_in(end_date)
    return {
        "polymarket_url": url,
        "closes_in": closes_in,
        "end_date": end_date,
        "market_status": (row or {}).get("status"),
    }
