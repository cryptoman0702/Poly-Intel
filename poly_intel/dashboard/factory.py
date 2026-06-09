from __future__ import annotations

from pathlib import Path

from flask import Flask

from poly_intel.config import DEFAULT_DB_PATH
from poly_intel.dashboard.extensions import AppContext


def create_app(db_path: Path | None = None) -> Flask:
    root = Path(__file__).parent
    app = Flask(
        __name__,
        template_folder=str(root / "templates"),
        static_folder=str(root / "static"),
        static_url_path="/static",
    )
    app.config["DB_PATH"] = str(db_path or DEFAULT_DB_PATH)
    app.extensions["poly_intel"] = AppContext(Path(app.config["DB_PATH"]))

    from poly_intel.dashboard.blueprints.api import api_bp
    from poly_intel.dashboard.blueprints.pages import pages_bp

    app.register_blueprint(pages_bp)
    app.register_blueprint(api_bp, url_prefix="/api/v1")

    from poly_intel.dashboard.blueprints.api import dashboard_data

    app.add_url_rule("/api/dashboard", view_func=dashboard_data, methods=["GET"])

    return app
