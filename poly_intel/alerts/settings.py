from __future__ import annotations

import json
from typing import Any

from poly_intel.alerts.models import EVENT_LABELS
from poly_intel.db import Database

SETTINGS_KEY = "alert_settings"

# All detectable event types (order for UI)
EVENT_TYPES: tuple[str, ...] = tuple(EVENT_LABELS.keys())

DEFAULT_EVENT_ENABLED: dict[str, bool] = {
    "smart_wallet_buy": True,
    "whale_buy": False,
    "smart_cluster_entry": True,
    "position_building": False,
    "spread_tightened": False,
}


def _default_settings() -> dict[str, Any]:
    return {
        "telegram_enabled": True,
        "events": dict(DEFAULT_EVENT_ENABLED),
    }


def get_alert_settings(db: Database) -> dict[str, Any]:
    db.init_schema()
    with db.connect() as conn:
        raw = db.get_state(conn, SETTINGS_KEY)
    if not raw:
        return _default_settings()
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return _default_settings()
    events = {**DEFAULT_EVENT_ENABLED, **(data.get("events") or {})}
    events = {k: bool(events.get(k, False)) for k in EVENT_TYPES}
    return {
        "telegram_enabled": bool(data.get("telegram_enabled", True)),
        "events": events,
    }


def save_alert_settings(db: Database, settings: dict[str, Any]) -> dict[str, Any]:
    current = get_alert_settings(db)
    if "telegram_enabled" in settings:
        current["telegram_enabled"] = bool(settings["telegram_enabled"])
    if "events" in settings and isinstance(settings["events"], dict):
        for key in EVENT_TYPES:
            if key in settings["events"]:
                current["events"][key] = bool(settings["events"][key])
    with db.session() as conn:
        db.set_state(conn, SETTINGS_KEY, json.dumps(current))
    return current


def get_active_detector_types(db: Database) -> list[str]:
    """Event detectors to run (independent of Telegram)."""
    settings = get_alert_settings(db)
    return [t for t in EVENT_TYPES if settings["events"].get(t)]


def get_enabled_event_types(db: Database) -> list[str]:
    """Event types that may be sent to Telegram."""
    settings = get_alert_settings(db)
    if not settings.get("telegram_enabled", True):
        return []
    return get_active_detector_types(db)


def is_telegram_alerts_enabled(db: Database) -> bool:
    return bool(get_alert_settings(db).get("telegram_enabled", True))


def settings_for_api(db: Database) -> dict[str, Any]:
    """Payload for dashboard: labels + enabled flags."""
    settings = get_alert_settings(db)
    types = [
        {
            "id": event_id,
            "label": EVENT_LABELS.get(event_id, event_id),
            "enabled": settings["events"].get(event_id, False),
            "default_enabled": DEFAULT_EVENT_ENABLED.get(event_id, False),
        }
        for event_id in EVENT_TYPES
    ]
    return {
        "telegram_enabled": settings["telegram_enabled"],
        "events": settings["events"],
        "types": types,
    }
