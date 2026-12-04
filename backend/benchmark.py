"""Query benchmarking.

Runs real queries repeatedly against the local databases and reports the
measured durations. Everything is a *local prototype benchmark*: it measures
DuckDB executing against two small SQLite files on this machine and says
nothing about real AWS or Azure performance. Nothing is estimated or invented.
"""
import time
from datetime import datetime, timezone

import pandas as pd

from backend.errors import AppError

PRESETS = [
    {"id": "unified-vs-native", "title": "Unified view vs. manual two-database query",
     "description": "Same question (running VMs) answered through the unified layer and by hand-writing both native queries.",
     "provider": "all",
     "queries": [
         {"label": "Unified view", "sql": "SELECT COUNT(*) AS running_vms FROM resources WHERE status = 'running' AND resource_type = 'Virtual Machine';"},
         {"label": "Native tables",
          "sql": ("SELECT (SELECT COUNT(*) FROM aws.ec2_instances WHERE status = 'running') +\n"
                  "       (SELECT COUNT(*) FROM azure.virtual_machines WHERE power_state = 'Running') AS running_vms;")}]},
    {"id": "cross-vs-single", "title": "Cross-database JOIN vs. single-database JOIN",
     "description": "Joining across aws.db and azure.db compared with joining two tables inside aws.db.",
     "provider": "all",
     "queries": [
         {"label": "Cross-database", "sql": "SELECT a.instance_id, b.account_name\nFROM aws.ec2_instances a\nJOIN azure.cloud_accounts b ON a.account_id = b.account_id;"},
         {"label": "Single database", "sql": "SELECT a.instance_id, b.account_name\nFROM aws.ec2_instances a\nJOIN aws.cloud_accounts b ON a.account_id = b.account_id;"}]},
    {"id": "filter-vs-scan", "title": "Filtered query vs. full scan",
     "description": "Effect of a WHERE clause on the unified resources table.",
     "provider": "all",
     "queries": [
         {"label": "Full scan", "sql": "SELECT * FROM resources;"},
         {"label": "Filtered", "sql": "SELECT * FROM resources WHERE provider = 'AWS' AND status = 'running';"}]},
]


class Benchmark:
    def __init__(self, engine, config):
        self.engine = engine
        self.cfg = config

    def presets(self):
        return PRESETS

    def run(self, queries, scope="all", runs=5, dialect="duckdb"):
        if not isinstance(queries, list) or not queries:
            raise AppError("empty_query", "Add at least one query to benchmark.", 400)
        if len(queries) > self.cfg.BENCHMARK_MAX_QUERIES:
            raise AppError("too_many_queries", f"You can compare at most {self.cfg.BENCHMARK_MAX_QUERIES} queries.", 400)
        try:
            runs = int(runs)
        except (TypeError, ValueError):
            raise AppError("invalid_runs", "Number of runs must be a whole number.", 400)
        if not 1 <= runs <= self.cfg.BENCHMARK_MAX_RUNS:
            raise AppError("invalid_runs", f"Number of runs must be between 1 and {self.cfg.BENCHMARK_MAX_RUNS}.", 400)

        budget_end = time.monotonic() + 30  # total wall-clock budget for one benchmark request
        results = []
        for i, q in enumerate(queries):
            label = (q.get("label") or f"Query {chr(65 + i)}").strip()[:40]
            sql = (q.get("sql") or "").strip()
            entry = {"label": label, "sql": sql, "durations_ms": [], "status": "success"}
            try:
                for _ in range(runs):
                    if time.monotonic() > budget_end:
                        entry["note"] = "Stopped early: 30-second benchmark time budget reached."
                        break
                    r = self.engine.execute(sql, scope, dialect)
                    entry["durations_ms"].append(r["duration_ms"])
                    entry.update(row_count=r["row_count"], query_type=r["query_type"], tables=r["tables"])
            except AppError as exc:
                entry.update(status="failed", error=exc.to_dict())
            d = entry["durations_ms"]
            if d:
                s = pd.Series(d)
                entry["stats"] = {
                    "runs_completed": len(d), "min_ms": round(float(s.min()), 3), "avg_ms": round(float(s.mean()), 3),
                    "median_ms": round(float(s.median()), 3), "max_ms": round(float(s.max()), 3),
                    "stdev_ms": round(float(s.std(ddof=0)), 3), "first_run_ms": round(float(s.iloc[0]), 3),
                    "warm_avg_ms": round(float(s.iloc[1:].mean()), 3) if len(d) > 1 else None}
            results.append(entry)

        ok = [r for r in results if r.get("stats")]
        fastest = min(ok, key=lambda r: r["stats"]["avg_ms"]) if len(ok) > 1 else None
        if fastest:
            base = fastest["stats"]["avg_ms"] or 1e-9
            for r in ok:
                r["stats"]["vs_fastest"] = round(r["stats"]["avg_ms"] / base, 2)
        return {
            "label": "Local prototype benchmark",
            "disclaimer": ("Measured on this server with DuckDB reading two small local SQLite databases. "
                           "These numbers are not representative of real AWS or Azure query performance."),
            "provider_scope": scope, "runs_requested": runs, "results": results,
            "fastest": fastest["label"] if fastest else None,
            "environment": {"engine": "DuckDB " + __import__("duckdb").__version__, "attach_mode": self.engine.db.attach_mode,
                            "measured_at": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")},
        }
