"""Flask review application for Brasswork Makerspace application drafts.

Responsibilities:

- Load pipeline outputs into SQLite on startup (re-import safe for decisions).
- Serve the JSON API under /api.
- Serve the committed static UI from app/static_ui (built by scripts/build_ui.sh).

No decision logic lives here: decisions are only written by an explicit PUT,
and rule results never change.
"""

from __future__ import annotations

from pathlib import Path

from flask import Flask, jsonify, request, send_from_directory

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
    static_ui_dir = Path(__file__).resolve().parent / "static_ui"

    app = Flask(__name__, static_folder=str(static_ui_dir), static_url_path="")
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
    def index() -> object:
        """Landing page: serve the static UI index."""

        return send_from_directory(str(static_ui_dir), "index.html")

    @app.get("/application/")
    @app.get("/application")
    def application_list() -> object:
        """Serve the static UI list/detail page for the application route."""

        return send_from_directory(str(static_ui_dir), "application/index.html")

    @app.get("/application/<path:subpath>")
    def application_subpath(subpath: str) -> object:
        """Serve static assets under the application route, falling back to
        index.html so the single-page application works client-side."""

        full_path = static_ui_dir / "application" / subpath
        if full_path.is_file():
            return send_from_directory(
                str(static_ui_dir / "application"), subpath
            )
        return send_from_directory(str(static_ui_dir), "application/index.html")

    @app.errorhandler(404)
    def not_found(error: object) -> tuple[jsonify, int]:
        """Return JSON 404 for unknown API paths, HTML otherwise."""

        if request.path.startswith("/api/"):
            return jsonify({"error": "not found"}), 404
        return send_from_directory(str(static_ui_dir), "index.html"), 404

    return app
