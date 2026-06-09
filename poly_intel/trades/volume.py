from __future__ import annotations


def trade_volume_usd(size: float, price: float) -> float:
    """Notional USD for a fill: shares × price."""
    return float(size) * float(price)
