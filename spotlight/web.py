from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from flask import Flask, jsonify, render_template, request

from . import db


def create_app() -> Flask:
    app = Flask(
        __name__,
        template_folder=str(Path(__file__).parent / "templates"),
        static_folder=str(Path(__file__).parent / "static"),
    )

    @app.route("/")
    def index():
        with db.session() as conn:
            kinds = list(db.stats(conn)["by_kind"].keys())
            tags = [dict(r) for r in db.list_tags(conn)]
            s = db.stats(conn)
        return render_template("index.html", kinds=sorted(kinds), tags=tags, stats=s)

    @app.route("/api/search")
    def api_search():
        q = (request.args.get("q") or "").strip()
        kinds = request.args.getlist("kind")
        tag = request.args.get("tag") or None
        limit = min(int(request.args.get("limit", 50)), 200)
        if not q:
            return jsonify({"results": []})
        try:
            with db.session() as conn:
                results = db.search(conn, q, kinds=kinds or None, tag=tag, limit=limit)
        except Exception as exc:
            return jsonify({"error": str(exc)}), 400
        return jsonify({"results": results})

    @app.route("/api/graph")
    def api_graph():
        limit = min(int(request.args.get("limit", 200)), 1000)
        with db.session() as conn:
            data = db.graph_data(conn, limit=limit)
        return jsonify(data)

    @app.route("/api/tags", methods=["GET"])
    def api_tags():
        with db.session() as conn:
            return jsonify({"tags": [dict(r) for r in db.list_tags(conn)]})

    @app.route("/api/documents/<int:doc_id>/tags", methods=["POST", "DELETE"])
    def api_doc_tags(doc_id: int):
        name = (request.json or {}).get("tag", "").strip()
        if not name:
            return jsonify({"error": "tag required"}), 400
        with db.session() as conn:
            if request.method == "POST":
                db.tag_document(conn, doc_id, name)
            else:
                db.untag_document(conn, doc_id, name)
            tags = db.tags_for_document(conn, doc_id)
        return jsonify({"tags": tags})

    @app.route("/api/open", methods=["POST"])
    def api_open():
        path = (request.json or {}).get("path", "")
        if not path:
            return jsonify({"error": "path required"}), 400
        if sys.platform != "darwin":
            return jsonify({"error": "open only supported on macOS"}), 400
        try:
            subprocess.Popen(["open", path])
        except Exception as exc:
            return jsonify({"error": str(exc)}), 500
        return jsonify({"ok": True})

    @app.route("/api/stats")
    def api_stats():
        with db.session() as conn:
            return jsonify(db.stats(conn))

    return app


def run(host: str = "127.0.0.1", port: int = 8765, debug: bool = False) -> None:
    app = create_app()
    print(f"\n  Spotlight UI →  http://{host}:{port}\n")
    app.run(host=host, port=port, debug=debug, use_reloader=False)
