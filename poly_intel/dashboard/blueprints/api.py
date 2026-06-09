from __future__ import annotations

from flask import Blueprint, jsonify, request

from poly_intel.dashboard.extensions import get_ctx
from poly_intel.dashboard.services.dashboard import DashboardService

api_bp = Blueprint("api", __name__)


def _service() -> DashboardService:
    return DashboardService(get_ctx().db)


@api_bp.get("/health")
def health():
    ctx = get_ctx()
    return jsonify({"ok": True, "db": str(ctx.db_path)})


@api_bp.get("/dashboard")
def dashboard_data():
    return jsonify(_service().full_payload())


@api_bp.get("/stats")
def stats_data():
    return jsonify(_service().stats())


@api_bp.get("/markets")
def markets_data():
    return jsonify(_service().markets())


@api_bp.get("/trades")
def trades_data():
    return jsonify(_service().trades())


@api_bp.get("/wallets")
def wallets_data():
    return jsonify(_service().wallets())


@api_bp.get("/smart-wallets")
def smart_wallets_data():
    return jsonify(_service().smart_wallets())


@api_bp.get("/leaderboard")
def leaderboard_data():
    from flask import request

    order = request.args.get("sort", "volume")
    if order not in ("volume", "trade_count", "avg_size"):
        order = "volume"
    return jsonify(_service().leaderboard(order_by=order))


@api_bp.get("/events")
def events_data():
    return jsonify(_service().events())


@api_bp.get("/alerts/settings")
def alert_settings_get():
    return jsonify(_service().alert_settings())


@api_bp.patch("/alerts/settings")
def alert_settings_patch():
    body = request.get_json(silent=True) or {}
    return jsonify(_service().update_alert_settings(body))


@api_bp.get("/wallets/<wallet>")
def wallet_detail_data(wallet: str):
    data = _service().wallet_detail(wallet)
    if data is None:
        return jsonify({"error": "Wallet not found"}), 404
    return jsonify(data)
