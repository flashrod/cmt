"""Flask review application for Brasswork Makerspace application drafts.

Responsibilities:

- Load pipeline outputs into SQLite on startup (re-import safe for decisions).
- Serve the JSON API under /api.

No decision logic lives here: decisions are only written by an explicit PUT,
and rule results never change.
"""

from __future__ import annotations

from pathlib import Path

from flask import Flask, jsonify, send_file

from app import db
from app.api import bp as api_bp, close_db
from app.importer import import_outputs


def create_app(
    input_dir: str | Path,
    output_dir: str | Path,
    db_path: str | Path = "decisions.db",
) -> Flask:
    """Build the Flask app, importing pipeline outputs once on startup.

    Missing or empty output files produce a warning stored on the app, not a
    crash. Decisions already in the database are never touched by the import.
    """

    input_dir = Path(input_dir)
    output_dir = Path(output_dir)
    db_path = Path(db_path)

    app = Flask(__name__)
    app.config["INPUT_DIR"] = input_dir
    app.config["OUTPUT_DIR"] = output_dir
    app.config["DB_PATH"] = db_path

    app.register_blueprint(api_bp)

    connection = db.connect(db_path)
    try:
        summary = import_outputs(connection, output_dir)
        app.config["IMPORT_SUMMARY"] = summary
    finally:
        connection.close()

    app.teardown_appcontext(close_db)

    @app.get("/health")
    def health() -> tuple[jsonify, int]:
        """Simple liveness check used by smoke tests."""

        return jsonify({"status": "ok"})

    @app.get("/")
    def index() -> tuple[jsonify, int]:
        """A tiny landing page until the static UI is committed in Stage 6."""

        static_ui = Path(__file__).resolve().parent / "static_ui" / "index.html"
        if static_ui.exists():
            return send_file(str(static_ui))
        return (
            jsonify(
                {
                    "name": "Brasswork review API",
                    "endpoints": [
                        "GET /api/meta",
                        "GET /api/areas",
                        "GET /api/applications",
                        "GET /api/applications/<id>",
                        "PUT /api/applications/<id>/decision",
                        "GET /api/decisions.csv",
                    ],
                }
            ),
            200,
        )

    return app
