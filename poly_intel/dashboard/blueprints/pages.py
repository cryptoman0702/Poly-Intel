from __future__ import annotations

from flask import Blueprint, render_template

pages_bp = Blueprint("pages", __name__)


@pages_bp.route("/")
def dashboard():
    return render_template("pages/dashboard.html", active_page="dashboard")


@pages_bp.route("/wallet/<wallet>")
def wallet_detail_page(wallet: str):
    return render_template(
        "pages/wallet_detail.html",
        wallet=wallet.lower().strip(),
        active_page="wallet",
    )
