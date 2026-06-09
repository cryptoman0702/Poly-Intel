from __future__ import annotations

from typing import Any


def implied_probability_pct(price: float | None) -> float | None:
    """
    Polymarket outcome prices are 0–1; implied probability for that outcome is price × 100.
    """
    if price is None:
        return None
    try:
        p = float(price)
    except (TypeError, ValueError):
        return None
    if p < 0 or p > 1:
        return None
    return round(p * 100, 2)


def enrich_trade(trade: dict[str, Any]) -> dict[str, Any]:
    """Attach probability_pct derived from fill price."""
    price = trade.get("price")
    if price is None:
        trade["price"] = 0.0
    pct = implied_probability_pct(trade.get("price"))
    if pct is not None:
        trade["probability_pct"] = pct
    return trade
