"""Command-line entry point for the Brasswork review app.

Starts a Flask server on 127.0.0.1 serving the JSON API and, once committed,
the static UI from app/static_ui. No Node is required: the UI is a static
export built and copied by scripts/build_ui.sh.
"""

from __future__ import annotations

import argparse
import sys

from app.server import create_app


def main(argv: list[str] | None = None) -> int:
    """Parse arguments, create the app and run the development server."""

    parser = argparse.ArgumentParser(
        prog="python -m app",
        description="Run the Brasswork review application.",
    )
    parser.add_argument(
        "--input",
        default="data",
        help="folder containing applications.jsonl and areas.json",
    )
    parser.add_argument(
        "--output",
        default="output",
        help="folder with pipeline outputs to import",
    )
    parser.add_argument(
        "--db",
        default="decisions.db",
        help="SQLite file for staff decisions (created if missing)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=5000,
        help="TCP port to listen on (default 5000)",
    )

    args = parser.parse_args(argv)

    app = create_app(args.input, args.output, args.db)
    print(
        f"review app on http://127.0.0.1:{args.port} "
        f"(db={args.db}, output={args.output})",
        file=sys.stderr,
    )
    app.run(host="127.0.0.1", port=args.port, debug=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
