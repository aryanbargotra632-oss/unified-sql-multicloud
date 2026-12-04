"""Flask application - Unified SQL Interface for Multi-Cloud Infrastructure Management and Querying.

Routes are thin: validation, execution, history, export, joins and benchmarking
all live in the ``backend`` package. The API always answers with JSON of the form
``{"success": true, ...}`` or ``{"success": false, "error": {"code", "message", "hint"}}``.
"""
import logging
import platform
import threading
import time
from collections import defaultdict, deque
from datetime import datetime, timezone

import duckdb
import sqlglot
from flask import Flask, jsonify, render_template, request, send_file
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix

from backend import unified_schema as us
from backend.auto_join import generate_join
from backend.benchmark import Benchmark
from backend.database_manager import DatabaseManager
from backend.errors import AppError
from backend.export_manager import ExportManager
from backend.query_engine import QueryEngine
from backend.query_history import QueryHistory
from backend.query_validator import SCOPE_LABELS, SUPPORTED_DIALECTS
from backend.relationship_detector import RelationshipDetector
from backend.resource_manager import ResourceManager
from backend.sample_queries import list_samples
from config import get_config

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("multicloud.app")


def _utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


class RateLimiter:
    """Tiny per-IP sliding-window limiter (protects the public demo from accidental floods)."""

    def __init__(self, per_minute):
        self.per_minute = per_minute
        self.hits = defaultdict(deque)
        self.lock = threading.Lock()

    def allow(self, key):
        if not self.per_minute:
            return True
        now = time.monotonic()
        with self.lock:
            q = self.hits[key]
            while q and now - q[0] > 60:
                q.popleft()
            if len(q) >= self.per_minute:
                return False
            q.append(now)
            if len(self.hits) > 5000:  # keep memory bounded
                self.hits.clear()
            return True


def create_app():
    cfg = get_config()
    app = Flask(__name__)
    app.config.from_object(cfg)
    if cfg.APP_ENV == "production":
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    db = DatabaseManager(cfg)
    db.initialize()
    engine = QueryEngine(db, cfg)
    history = QueryHistory(cfg.HISTORY_DB_PATH, cfg.HISTORY_MAX_ROWS)
    exports = ExportManager(cfg.EXPORT_DIR, cfg.EXPORT_KEEP_FILES)
    resources = ResourceManager(db)
    detector = RelationshipDetector(db)
    bench = Benchmark(engine, cfg)
    limiter = RateLimiter(cfg.RATE_LIMIT_PER_MINUTE)

    # ----------------------------------------------------------- helpers
    def body():
        data = request.get_json(silent=True)
        if data is None and request.data:
            raise AppError("invalid_json", "The request body must be valid JSON.", 400)
        if data is not None and not isinstance(data, dict):
            raise AppError("invalid_json", "The request body must be a JSON object.", 400)
        return data or {}

    def ok(payload=None, status=200):
        out = {"success": True}
        out.update(payload or {})
        return jsonify(out), status

    def scope_of(data):
        return str(data.get("provider") or data.get("scope") or "all").lower()

    def dialect_of(data):
        return str(data.get("dialect") or "duckdb").lower()

    def throttle():
        if not limiter.allow(request.remote_addr or "unknown"):
            raise AppError("rate_limited", "Too many requests - please wait a few seconds and try again.", 429)

    def run_and_record(sql, scope, dialect, source):
        """Execute a user query for real, store its CSV export and its history row."""
        try:
            result = engine.execute(sql, scope, dialect)
        except AppError as exc:
            if exc.code != "empty_query":
                try:
                    history.add(sql, scope if scope in us.VALID_SCOPES else "all", "failed",
                                error_code=exc.code, error_message=exc.message, source=source)
                except Exception:
                    log.exception("could not write query history")
            raise
        except Exception:
            log.exception("unexpected engine failure")
            try:
                history.add(sql, scope, "failed", error_code="internal_error",
                            error_message="Unexpected internal error.", source=source)
            except Exception:
                pass
            raise AppError("internal_error", "Something went wrong while running the query.", 500)
        result["export_id"] = exports.save(result["columns"], result["rows"])
        try:
            result["history_id"] = history.add(sql, scope, "success", result["duration_ms"], result["row_count"],
                                               result["query_type"], source=source)
        except Exception:
            log.exception("could not write query history")
        return result

    # ------------------------------------------------------------ pages
    @app.route("/")
    def index():
        return render_template("index.html", app_name=cfg.APP_NAME, short_name=cfg.APP_SHORT_NAME,
                               version=cfg.VERSION, scope_labels=SCOPE_LABELS)

    # ----------------------------------------------------------- system
    @app.get("/api/health")
    def health():
        dbs = {k: db.check(k) for k in ("aws", "azure", "history")}
        healthy = all(v["status"] == "connected" for v in dbs.values())
        payload = {"success": healthy, "status": "ok" if healthy else "degraded", "time": _utc_now(),
                   "version": cfg.VERSION, "databases": dbs, "engine": db.runtime_info()}
        return jsonify(payload), (200 if healthy else 503)

    @app.get("/api/settings")
    def settings():
        import os
        return ok({"settings": {
            "app_name": cfg.APP_NAME, "version": cfg.VERSION, "environment": cfg.APP_ENV,
            "query_timeout_seconds": cfg.QUERY_TIMEOUT_SECONDS, "max_result_rows": cfg.MAX_RESULT_ROWS,
            "max_sql_length": cfg.MAX_SQL_LENGTH, "history_max_rows": cfg.HISTORY_MAX_ROWS,
            "rate_limit_per_minute": cfg.RATE_LIMIT_PER_MINUTE, "dialects": list(SUPPORTED_DIALECTS),
            "benchmark_max_runs": cfg.BENCHMARK_MAX_RUNS, "memory_limit": cfg.DUCKDB_MEMORY_LIMIT,
            "data_dir": os.path.basename(cfg.DATA_DIR) or cfg.DATA_DIR,
            "python": platform.python_version(), "duckdb": duckdb.__version__, "sqlglot": sqlglot.__version__,
            "sqlite": db.runtime_info()["sqlite_version"], "attach_mode": db.attach_mode,
            "attach_reason": db.attach_reason, "lockdown": db.lockdown_ok}})

    # -------------------------------------------------------- dashboard
    @app.get("/api/dashboard/stats")
    def dashboard_stats():
        return ok(resources.dashboard_stats())

    @app.get("/api/resources")
    def api_resources():
        a = request.args
        data = resources.list_resources(
            q=a.get("q", ""), provider=a.get("provider", ""), resource_type=a.get("resource_type", ""),
            status=a.get("status", ""), region=a.get("region", ""), sort=a.get("sort", "resource_name"),
            order=a.get("order", "asc"), page=a.get("page", 1), per_page=a.get("per_page", 25))
        return ok(data)

    # --------------------------------------------------------- providers
    def provider_card(key):
        info = db.check(key)
        native = {"aws": ("ec2_instances", "s3_buckets", "vpc_networks"),
                  "azure": ("virtual_machines", "blob_storage", "virtual_networks")}[key]
        tables = info.get("tables", {})
        mapping = [m for m in us.mapping_overview() if m["provider_key"] == key]
        return {
            "key": key, "name": "AWS" if key == "aws" else "Microsoft Azure",
            "simulated": True,
            "label": "Simulated cloud data source (local SQLite database)",
            "database_file": info["file"], "database_status": "Available" if info["exists"] else "Missing",
            "connectivity": info["status"], "message": info.get("message"),
            "total_resources": sum(tables.get(t, 0) for t in native) if tables else 0,
            "table_count": info.get("table_count", 0), "tables": tables, "size_kb": info.get("size_kb"),
            "latency_ms": info.get("latency_ms"), "integrity": info.get("integrity"),
            "mapping": [{"source_table": m["source_table"], "category": m["category"]} for m in mapping],
            "checked_at": _utc_now(),
        }

    @app.get("/api/providers")
    def providers():
        return ok({"providers": [provider_card("aws"), provider_card("azure")], "attach_mode": db.attach_mode,
                   "attach_reason": db.attach_reason,
                   "notice": "Both providers are simulated with local SQLite databases. "
                             "No live AWS or Azure account is connected."})

    @app.post("/api/providers/<key>/test")
    def provider_test(key):
        if key not in ("aws", "azure"):
            raise AppError("invalid_provider", "Unknown provider.", 404)
        card = provider_card(key)
        t0 = time.perf_counter()
        steps = [{"step": "SQLite file opens read-only and passes integrity check", "ok": card["connectivity"] == "connected",
                  "detail": card["message"]}]
        try:
            con = db.duckdb_connection(key)
            n = con.execute("SELECT COUNT(*) FROM resources").fetchone()[0]
            con.close()
            steps.append({"step": f"DuckDB query engine can read the {card['name']} source "
                                  f"({db.attach_mode} mode)", "ok": True, "detail": f"{n} unified resources visible"})
        except AppError as exc:
            steps.append({"step": "DuckDB query engine can read the source", "ok": False, "detail": exc.message})
        passed = all(s["ok"] for s in steps)
        return ok({"provider": key, "passed": passed, "steps": steps, "card": card,
                   "duration_ms": round((time.perf_counter() - t0) * 1000, 2)})

    @app.get("/api/schema")
    def schema():
        native = {}
        for p in ("aws", "azure"):
            if db.exists(p):
                native[p] = [{"name": t, "columns": m["columns"], "foreign_keys": m["foreign_keys"]}
                             for t, m in db.native_tables(p).items()]
        return ok({"unified": us.unified_catalog(), "native": native, "mapping": us.mapping_overview()})

    # ------------------------------------------------------------ query
    @app.post("/api/query/execute")
    def query_execute():
        throttle()
        data = body()
        result = run_and_record(data.get("sql"), scope_of(data), dialect_of(data), str(data.get("source") or "editor")[:20])
        return ok(result)

    @app.post("/api/query/validate")
    def query_validate():
        throttle()
        data = body()
        analysis = engine.validate(data.get("sql"), scope_of(data), dialect_of(data))
        return ok({"validation": analysis})

    @app.post("/api/query/format")
    def query_format():
        data = body()
        return ok({"sql": engine.format(data.get("sql"), dialect_of(data))})

    @app.get("/api/query/samples")
    def query_samples():
        return ok({"samples": list_samples()})

    @app.get("/api/query/history")
    def query_history_list():
        a = request.args
        return ok(history.list(a.get("q", "").strip(), a.get("status", ""), a.get("page", 1), a.get("per_page", 25)))

    @app.get("/api/query/history/<int:entry_id>")
    def query_history_get(entry_id):
        return ok({"entry": history.get(entry_id)})

    @app.delete("/api/query/history/<int:entry_id>")
    def query_history_delete_one(entry_id):
        history.delete(entry_id)
        return ok({"deleted": 1})

    @app.delete("/api/query/history")
    def query_history_clear():
        if body().get("confirm") is not True:
            raise AppError("confirmation_required", "Clearing the history needs confirmation.", 400)
        return ok({"deleted": history.clear()})

    @app.post("/api/query/history/reexecute")
    def query_history_reexecute():
        throttle()
        entry_id = body().get("id")
        try:
            entry = history.get(int(entry_id))
        except (TypeError, ValueError):
            raise AppError("invalid_id", "A numeric history id is required.", 400)
        result = run_and_record(entry["sql_text"], entry["provider_scope"], "duckdb", "rerun")
        result["rerun_of"] = entry["id"]
        result["sql"] = entry["sql_text"]
        return ok(result)

    @app.get("/api/query/export")
    def query_export():
        path = exports.resolve(request.args.get("id"))
        return send_file(path, mimetype="text/csv", as_attachment=True, download_name=exports.download_name())

    # ------------------------------------------------------- auto join
    @app.get("/api/join/catalog")
    def join_catalog():
        return ok({"databases": detector.catalog(), "join_types": ["INNER", "LEFT", "RIGHT", "FULL OUTER"]})

    @app.post("/api/join/detect")
    def join_detect():
        d = body()
        for k in ("left_database", "left_table", "right_database", "right_table"):
            if not d.get(k):
                raise AppError("missing_field", f"'{k}' is required.", 400)
        return ok(detector.detect(d["left_database"], d["left_table"], d["right_database"], d["right_table"]))

    @app.post("/api/join/generate")
    def join_generate():
        d = body()
        for k in ("left_database", "left_table", "right_database", "right_table"):
            if not d.get(k):
                raise AppError("missing_field", f"'{k}' is required.", 400)
        out = generate_join(detector, d["left_database"], d["left_table"], d["right_database"], d["right_table"],
                            d.get("join_type"), d.get("pairs"), d.get("limit", 100))
        try:  # prove the generated SQL is valid before handing it to the user
            engine.validate(out["sql"], out["recommended_scope"])
            out["validation"] = {"valid": True, "message": "Generated SQL validated against the live schema."}
        except AppError as exc:
            out["validation"] = {"valid": False, "message": exc.message}
        return ok(out)

    # -------------------------------------------------------- benchmark
    @app.get("/api/benchmark/presets")
    def benchmark_presets():
        return ok({"presets": bench.presets(), "max_runs": cfg.BENCHMARK_MAX_RUNS,
                   "max_queries": cfg.BENCHMARK_MAX_QUERIES})

    @app.post("/api/benchmark/run")
    def benchmark_run():
        throttle()
        d = body()
        return ok(bench.run(d.get("queries"), scope_of(d), d.get("runs", 5), dialect_of(d)))

    # ----------------------------------------------------------- errors
    @app.errorhandler(AppError)
    def handle_app_error(exc):
        return jsonify({"success": False, "error": exc.to_dict()}), exc.status

    @app.errorhandler(HTTPException)
    def handle_http(exc):
        if request.path.startswith("/api/"):
            msgs = {404: "That API endpoint does not exist.", 405: "That HTTP method is not supported here.",
                    413: "The request is too large.", 400: "Bad request."}
            return jsonify({"success": False, "error": {"code": f"http_{exc.code}",
                                                        "message": msgs.get(exc.code, exc.name)}}), exc.code
        return exc

    @app.errorhandler(Exception)
    def handle_unexpected(exc):
        log.exception("unhandled error")  # full traceback stays in the server log only
        return jsonify({"success": False, "error": {"code": "internal_error",
                        "message": "An unexpected error occurred. Please try again."}}), 500

    @app.after_request
    def headers(resp):
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "SAMEORIGIN"
        resp.headers["Referrer-Policy"] = "same-origin"
        resp.headers["Content-Security-Policy"] = ("default-src 'self'; img-src 'self' data:; "
                                                   "style-src 'self' 'unsafe-inline'; font-src 'self'; script-src 'self'")
        if request.path.startswith("/api/"):
            resp.headers["Cache-Control"] = "no-store"
        return resp

    app.config["MAX_CONTENT_LENGTH"] = 256 * 1024
    app.extensions["services"] = {"db": db, "engine": engine, "history": history, "exports": exports}
    return app


app = create_app()

if __name__ == "__main__":
    import os
    app.run(host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", 5000)),
            debug=app.config.get("DEBUG", False), use_reloader=False)
