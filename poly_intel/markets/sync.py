from __future__ import annotations

import json
import logging
from typing import Any

import httpx

from poly_intel.config import GAMMA_API, GAMMA_PAGE_LIMIT
from poly_intel.db import Database, utc_now_iso
from poly_intel.http_client import make_client
from poly_intel.markets.urls import build_polymarket_url_from_event, cache_event_url

logger = logging.getLogger(__name__)


def _parse_json_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(v) for v in value]
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
            if isinstance(parsed, list):
                return [str(v) for v in parsed]
        except json.JSONDecodeError:
            pass
    return []


def _event_category(event: dict[str, Any]) -> str | None:
    tags = event.get("tags") or []
    labels = [t.get("label") for t in tags if isinstance(t, dict) and t.get("label")]
    return ", ".join(labels) if labels else None


def _market_status(market: dict[str, Any]) -> str:
    if market.get("closed"):
        return "closed"
    if market.get("archived"):
        return "archived"
    if market.get("active") and market.get("acceptingOrders", True):
        return "active"
    if market.get("active"):
        return "active"
    return "inactive"


def _row_from_market(
    market: dict[str, Any],
    *,
    event_id: str | None = None,
    category: str | None = None,
    event: dict[str, Any] | None = None,
) -> dict[str, Any]:
    volume = market.get("volumeNum") or market.get("volume") or 0
    liquidity = market.get("liquidityNum") or market.get("liquidity") or 0
    ev = event or {}
    if not ev and market.get("events"):
        nested = market["events"][0]
        if isinstance(nested, dict):
            ev = nested
    if not event_id and ev.get("id"):
        event_id = str(ev["id"])
    event_slug = (ev.get("slug") or "").strip() or None
    polymarket_url = build_polymarket_url_from_event(ev) if event_slug else None
    return {
        "market_id": str(market["id"]),
        "slug": market.get("slug") or "",
        "title": market.get("question") or market.get("title") or "",
        "category": category,
        "outcomes": _parse_json_list(market.get("outcomes")),
        "token_ids": _parse_json_list(market.get("clobTokenIds")),
        "volume": float(volume) if volume else 0.0,
        "liquidity": float(liquidity) if liquidity else 0.0,
        "end_date": market.get("endDate") or market.get("endDateIso") or ev.get("endDate") or ev.get("endDateIso"),
        "status": _market_status(market),
        "condition_id": market.get("conditionId"),
        "event_id": event_id,
        "event_slug": event_slug,
        "polymarket_url": polymarket_url,
    }


def _fetch_page(
    client: httpx.Client, path: str, params: dict[str, Any]
) -> list[dict[str, Any]] | None:
    """Return a page of results, or None when pagination is exhausted (e.g. offset cap)."""
    response = client.get(f"{GAMMA_API}{path}", params=params)
    if response.status_code == 422:
        logger.debug("Pagination limit reached for %s at offset=%s", path, params.get("offset"))
        return None
    response.raise_for_status()
    page = response.json()
    if not isinstance(page, list):
        logger.warning("Unexpected response from %s: %s", path, type(page))
        return None
    return page


def _paginate(client: httpx.Client, path: str, extra_params: dict[str, Any]) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    offset = 0
    while True:
        params = {**extra_params, "limit": GAMMA_PAGE_LIMIT, "offset": offset}
        page = _fetch_page(client, path, params)
        if page is None or not page:
            break
        results.extend(page)
        if len(page) < GAMMA_PAGE_LIMIT:
            break
        offset += GAMMA_PAGE_LIMIT
    return results


def sync_markets(db: Database, *, active_only: bool = True) -> dict[str, int]:
    """
    Fetch gamma /events and /markets and upsert into SQLite.
    Returns counts of upserted markets from each source.
    """
    db.init_schema()
    params: dict[str, Any] = {}
    if active_only:
        params = {"active": "true", "closed": "false"}

    counts = {"events": 0, "markets_endpoint": 0}

    with make_client() as client:
        events = _paginate(client, "/events", params)
        markets_direct = _paginate(client, "/markets", params)

        seen: set[str] = set()

        with db.session() as conn:
            for event in events:
                event_id = str(event.get("id", ""))
                category = _event_category(event)
                cache_event_url(db, event, conn=conn)
                for market in event.get("markets") or []:
                    if not market.get("id"):
                        continue
                    row = _row_from_market(
                        market, event_id=event_id, category=category, event=event
                    )
                    db.upsert_market(conn, **row)
                    seen.add(row["market_id"])
                    counts["events"] += 1
                if counts["events"] % 500 == 0 and counts["events"]:
                    conn.commit()

        with db.session() as conn:
            for market in markets_direct:
                market_id = str(market.get("id", ""))
                if not market_id or market_id in seen:
                    continue
                category = _event_category(market) if market.get("tags") else None
                event_id = None
                nested_event: dict[str, Any] | None = None
                if not category and market.get("events"):
                    ev = market["events"][0]
                    if isinstance(ev, dict):
                        nested_event = ev
                        category = _event_category(ev)
                        event_id = str(ev.get("id", ""))
                if nested_event:
                    cache_event_url(db, nested_event, conn=conn)
                row = _row_from_market(
                    market, event_id=event_id, category=category, event=nested_event
                )
                db.upsert_market(conn, **row)
                counts["markets_endpoint"] += 1
            db.set_state(conn, "last_market_sync", utc_now_iso())

        total = counts["events"] + counts["markets_endpoint"]
        logger.info(
            "Synced %s markets (%s from events, %s standalone)",
            total,
            counts["events"],
            counts["markets_endpoint"],
        )

    return counts
