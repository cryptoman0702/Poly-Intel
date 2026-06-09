from __future__ import annotations

import logging
import re
import sqlite3
from typing import TYPE_CHECKING, Any

from poly_intel.config import GAMMA_API
from poly_intel.db import utc_now_iso
from poly_intel.http_client import make_client

if TYPE_CHECKING:
    from poly_intel.db import Database

logger = logging.getLogger(__name__)


def _slugify(text: str) -> str:
    text = (text or "").strip().lower()
    text = re.sub(r"[^\w\s-]", "", text)
    text = re.sub(r"[\s_]+", "-", text)
    return text.strip("-")


def _tag_slugs(event: dict[str, Any]) -> set[str]:
    return {
        str(t.get("slug", "")).lower()
        for t in event.get("tags") or []
        if isinstance(t, dict) and t.get("slug")
    }


def _esports_game_slug(event_slug: str, tag_slugs: set[str]) -> str | None:
    if event_slug.startswith("cs2-") or "counter-strike-2" in tag_slugs:
        return "cs2"
    if event_slug.startswith("lol-") or "league-of-legends" in tag_slugs:
        return "lol"
    if event_slug.startswith("val-") or "valorant" in tag_slugs:
        return "valorant"
    if event_slug.startswith("dota-") or "dota-2" in tag_slugs:
        return "dota2"
    return None


def _event_page_url(event_slug: str) -> str:
    return f"https://polymarket.com/event/{event_slug.strip()}"


def _sanitize_polymarket_url(url: str | None, event_slug: str | None) -> str | None:
    """Fix legacy /sports/... URLs that 404 on Polymarket."""
    if not url:
        return None
    slug = (event_slug or "").strip()
    if slug and "/sports/" in url:
        return _event_page_url(slug)
    return url


def build_polymarket_url_from_event(event: dict[str, Any]) -> str | None:
    """Build canonical Polymarket page URL from a Gamma event payload."""
    event_slug = (event.get("slug") or "").strip()
    if not event_slug:
        return None

    tags = _tag_slugs(event)
    meta = event.get("eventMetadata") or {}
    league = _slugify(str(meta.get("league") or ""))

    # Only esports uses a nested path; sports/tennis/... URLs 404 — use /event/{slug}.
    if "esports" in tags:
        game = _esports_game_slug(event_slug, tags)
        if game and league:
            return f"https://polymarket.com/esports/{game}/{league}/{event_slug}"
        if game:
            return f"https://polymarket.com/esports/{game}/{event_slug}"
        return f"https://polymarket.com/esports/{event_slug}"

    return _event_page_url(event_slug)


def fetch_event_by_slug(event_slug: str) -> dict[str, Any] | None:
    slug = (event_slug or "").strip()
    if not slug:
        return None
    try:
        with make_client() as client:
            response = client.get(f"{GAMMA_API}/events/slug/{slug}")
            if response.status_code == 404:
                return None
            response.raise_for_status()
            data = response.json()
            return data if isinstance(data, dict) else None
    except Exception as exc:
        logger.debug("Gamma event fetch failed for %s: %s", slug, exc)
        return None


def fetch_market_by_slug(slug: str) -> dict[str, Any] | None:
    slug = (slug or "").strip()
    if not slug:
        return None
    try:
        with make_client() as client:
            response = client.get(f"{GAMMA_API}/markets/slug/{slug}")
            if response.status_code == 404:
                return None
            response.raise_for_status()
            data = response.json()
            return data if isinstance(data, dict) else None
    except Exception as exc:
        logger.debug("Gamma market fetch failed for %s: %s", slug, exc)
        return None


def fetch_event_for_slug(slug: str) -> dict[str, Any] | None:
    """Resolve Gamma event payload from an event or market slug."""
    slug = (slug or "").strip()
    if not slug:
        return None
    event = fetch_event_by_slug(slug)
    if event:
        return event
    market = fetch_market_by_slug(slug)
    if not market:
        return None
    nested = market.get("events") or []
    if nested and isinstance(nested[0], dict):
        nested_event = nested[0]
        if nested_event.get("slug"):
            full = fetch_event_by_slug(str(nested_event["slug"]))
            return full or nested_event
    return None


def cache_event_url(
    db: Database | None,
    event: dict[str, Any],
    *,
    conn: sqlite3.Connection | None = None,
) -> str | None:
    event_slug = (event.get("slug") or "").strip()
    url = build_polymarket_url_from_event(event)
    if not event_slug or not url:
        return url
    end_date = event.get("endDate") or event.get("endDateIso")
    event_id = str(event.get("id") or "")

    def _write(connection: sqlite3.Connection) -> None:
        connection.execute(
            """
            INSERT INTO event_urls (event_slug, polymarket_url, end_date, updated_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(event_slug) DO UPDATE SET
                polymarket_url=excluded.polymarket_url,
                end_date=excluded.end_date,
                updated_at=excluded.updated_at
            """,
            (event_slug, url, end_date, utc_now_iso()),
        )
        if event_id:
            connection.execute(
                """
                UPDATE markets
                SET event_slug = ?, polymarket_url = ?
                WHERE event_id = ?
                """,
                (event_slug, url, event_id),
            )

    if conn is not None:
        _write(conn)
    elif db is not None:
        with db.session() as connection:
            _write(connection)
    return url


def resolve_polymarket_url(
    db: Database | None,
    *,
    slug: str | None = None,
    event_slug: str | None = None,
    condition_id: str | None = None,
    event_id: str | None = None,
) -> str | None:
    """Resolve the public Polymarket page URL for a trade/market."""
    market_slug = (slug or "").strip()
    parent_slug = (event_slug or "").strip()

    if db is not None:
        with db.connect() as conn:
            row = None
            if condition_id:
                row = conn.execute(
                    """
                    SELECT slug, event_id, event_slug, polymarket_url, end_date
                    FROM markets WHERE LOWER(condition_id) = ? LIMIT 1
                    """,
                    (condition_id.lower(),),
                ).fetchone()
            if row is None and market_slug:
                row = conn.execute(
                    """
                    SELECT slug, event_id, event_slug, polymarket_url, end_date
                    FROM markets WHERE LOWER(slug) = ? LIMIT 1
                    """,
                    (market_slug.lower(),),
                ).fetchone()

            if row:
                cached_url = _sanitize_polymarket_url(
                    row["polymarket_url"], parent_slug or row["event_slug"] or market_slug
                )
                if cached_url:
                    return cached_url
                parent_slug = parent_slug or (row["event_slug"] or "")
                event_id = event_id or row["event_id"]
                if event_id:
                    sibling = conn.execute(
                        """
                        SELECT polymarket_url, event_slug FROM markets
                        WHERE event_id = ? AND polymarket_url IS NOT NULL AND polymarket_url != ''
                        LIMIT 1
                        """,
                        (event_id,),
                    ).fetchone()
                    if sibling and sibling["polymarket_url"]:
                        clean = _sanitize_polymarket_url(
                            sibling["polymarket_url"], sibling["event_slug"] or parent_slug
                        )
                        if clean:
                            return clean

            lookup_slug = parent_slug or market_slug
            if lookup_slug:
                cached = conn.execute(
                    """
                    SELECT polymarket_url FROM event_urls
                    WHERE event_slug = ? LIMIT 1
                    """,
                    (lookup_slug,),
                ).fetchone()
                if cached and cached["polymarket_url"]:
                    clean = _sanitize_polymarket_url(cached["polymarket_url"], lookup_slug)
                    if clean:
                        return clean

    lookup_slug = parent_slug or market_slug
    if lookup_slug and db is not None:
        event = fetch_event_for_slug(lookup_slug)
        if event:
            return cache_event_url(db, event)

    if parent_slug:
        return _event_page_url(parent_slug)
    if market_slug:
        return _event_page_url(market_slug)
    return None
