from __future__ import annotations

from pathlib import Path

from poly_intel.db import Database


class AppContext:
    """Application-scoped database access for the web dashboard."""

    def __init__(self, db_path: Path) -> None:
        self.db = Database(db_path)
        self.db.init_schema()

    @property
    def db_path(self) -> Path:
        return self.db.path


def get_ctx() -> AppContext:
    from flask import current_app

    return current_app.extensions["poly_intel"]
