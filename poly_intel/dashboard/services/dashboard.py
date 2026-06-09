from __future__ import annotations

from typing import Any

from poly_intel.db import Database
from poly_intel.queries import (
    dashboard_payload,
    list_events,
    list_markets,
    list_smart_wallets,
    list_trades,
    list_active_wallets,
    stats,
    wallet_detail,
)


class DashboardService:
    def __init__(self, db: Database) -> None:
        self.db = db

    def full_payload(self) -> dict[str, Any]:
        return dashboard_payload(self.db)

    def stats(self) -> dict[str, Any]:
        return stats(self.db)

    def markets(self, *, limit: int = 50) -> list[dict[str, Any]]:
        from poly_intel.queries import _rows_to_dicts

        return _rows_to_dicts(list_markets(self.db, status="active", limit=limit))

    def trades(self, *, limit: int = 50) -> list[dict[str, Any]]:
        from poly_intel.queries import _rows_to_dicts

        return _rows_to_dicts(list_trades(self.db, limit=limit))

    def wallets(self, *, limit: int = 50) -> list[dict[str, Any]]:
        from poly_intel.queries import _rows_to_dicts
        import time

        since = int(time.time()) - 168 * 3600
        return _rows_to_dicts(
            list_active_wallets(self.db, since_timestamp=since, limit=limit)
        )

    def smart_wallets(self, *, limit: int = 100) -> list[dict[str, Any]]:
        from poly_intel.queries import _rows_to_dicts

        return _rows_to_dicts(list_smart_wallets(self.db, limit=limit))

    def leaderboard(
        self, *, order_by: str = "volume", limit: int = 100
    ) -> list[dict[str, Any]]:
        from poly_intel.queries import _rows_to_dicts, list_wallet_leaderboard

        return _rows_to_dicts(
            list_wallet_leaderboard(self.db, order_by=order_by, limit=limit)
        )

    def events(self, *, limit: int = 50) -> list[dict[str, Any]]:
        from poly_intel.queries import _rows_to_dicts

        return _rows_to_dicts(list_events(self.db, limit=limit))

    def alert_settings(self) -> dict[str, Any]:
        from poly_intel.alerts.settings import settings_for_api

        return settings_for_api(self.db)

    def update_alert_settings(self, payload: dict) -> dict[str, Any]:
        from poly_intel.alerts.settings import save_alert_settings, settings_for_api

        save_alert_settings(self.db, payload)
        return settings_for_api(self.db)

    def wallet_detail(self, wallet: str) -> dict[str, Any] | None:
        return wallet_detail(self.db, wallet)
