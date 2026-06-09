from __future__ import annotations

import argparse
from pathlib import Path

from poly_intel.config import DEFAULT_DB_PATH
from poly_intel.dashboard.factory import create_app


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Poly-Intel web dashboard")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5050)
    parser.add_argument("--debug", action="store_true")
    args = parser.parse_args(argv)

    app = create_app(args.db)
    print(f"Dashboard: http://{args.host}:{args.port}/")
    app.run(host=args.host, port=args.port, debug=args.debug, threaded=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
