"""Dashboard statistics and the Resource Explorer (all numbers come from live DuckDB queries)."""
from datetime import datetime, timezone

from backend.errors import AppError
from backend.query_engine import to_json_value

SORTABLE = {"resource_name", "resource_id", "provider", "resource_type", "region", "status",
            "cpu_usage", "memory_gb", "storage_gb", "created_at", "account_id", "geography"}
LIST_COLUMNS = ["resource_id", "resource_name", "account_id", "provider", "resource_type", "region", "geography",
                "status", "cpu_cores", "cpu_usage", "memory_gb", "storage_gb", "created_at",
                "source_database", "source_table"]


class ResourceManager:
    def __init__(self, db_manager):
        self.db = db_manager

    def _rows(self, con, sql, params=None):
        cur = con.execute(sql, params or [])
        cols = [d[0] for d in cur.description]
        return [{c: to_json_value(v) for c, v in zip(cols, r)} for r in cur.fetchall()]

    # ------------------------------------------------------------ dashboard
    def dashboard_stats(self):
        con = self.db.duckdb_connection("all")
        try:
            one = self._rows(con, """
                SELECT COUNT(*) AS total,
                       COUNT(*) FILTER (WHERE provider = 'AWS')   AS aws_total,
                       COUNT(*) FILTER (WHERE provider = 'Azure') AS azure_total,
                       COUNT(*) FILTER (WHERE status = 'running') AS running,
                       COUNT(*) FILTER (WHERE status = 'stopped') AS stopped,
                       COUNT(*) FILTER (WHERE cpu_usage > 70)     AS high_cpu,
                       ROUND(AVG(cpu_usage), 1)                   AS avg_cpu,
                       ROUND(SUM(storage_gb) FILTER (WHERE resource_type = 'Storage'), 1) AS storage_gb
                FROM resources""")[0]
            one["storage_resources"] = self._rows(con, "SELECT COUNT(*) AS n FROM storage")[0]["n"]
            one["network_resources"] = self._rows(con, "SELECT COUNT(*) AS n FROM networks")[0]["n"]
            one["accounts"] = self._rows(con, "SELECT COUNT(*) AS n FROM cloud_accounts")[0]["n"]
            charts = {
                "by_provider": self._rows(con, "SELECT provider, COUNT(*) AS total FROM resources GROUP BY provider ORDER BY provider"),
                "by_type": self._rows(con, "SELECT resource_type, provider, COUNT(*) AS total FROM resources "
                                           "GROUP BY resource_type, provider ORDER BY resource_type, provider"),
                "vm_status": self._rows(con, "SELECT status, COUNT(*) AS total FROM compute_instances "
                                             "GROUP BY status ORDER BY total DESC"),
                "by_region": self._rows(con, "SELECT geography, provider, COUNT(*) AS total FROM resources "
                                             "GROUP BY geography, provider ORDER BY geography, provider"),
                "top_accounts": self._rows(con, "SELECT r.account_id, COUNT(*) AS total FROM resources r "
                                                "GROUP BY r.account_id ORDER BY total DESC, r.account_id LIMIT 8"),
            }
            sources = self._rows(con, "SELECT source_database, source_table, COUNT(*) AS total FROM resources "
                                      "GROUP BY source_database, source_table ORDER BY source_database, source_table")
        finally:
            con.close()
        return {"totals": one, "charts": charts, "sources": sources,
                "attach_mode": self.db.attach_mode,
                "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")}

    # ------------------------------------------------------------- explorer
    def facets(self, con=None):
        own = con is None
        con = con or self.db.duckdb_connection("all")
        try:
            def col(c):
                return [r[0] for r in con.execute(f"SELECT DISTINCT {c} FROM resources WHERE {c} IS NOT NULL ORDER BY 1").fetchall()]
            return {"providers": col("provider"), "resource_types": col("resource_type"),
                    "statuses": col("status"), "regions": col("region")}
        finally:
            if own:
                con.close()

    def list_resources(self, q="", provider="", resource_type="", status="", region="",
                       sort="resource_name", order="asc", page=1, per_page=25):
        sort = sort if sort in SORTABLE else "resource_name"
        order = "DESC" if str(order).lower() == "desc" else "ASC"
        try:
            page = max(int(page), 1)
            per_page = min(max(int(per_page), 1), 100)
        except (TypeError, ValueError):
            raise AppError("invalid_pagination", "page and per_page must be numbers.", 400)

        where, params = [], []
        if q:
            like = f"%{q.strip().lower()}%"
            where.append("(lower(resource_name) LIKE ? OR lower(resource_id) LIKE ? OR lower(account_id) LIKE ? "
                         "OR lower(region) LIKE ? OR lower(status) LIKE ?)")
            params += [like] * 5
        for column, value in (("provider", provider), ("resource_type", resource_type),
                              ("status", status), ("region", region)):
            if value:
                where.append(f"lower({column}) = ?")
                params.append(value.lower())
        clause = ("WHERE " + " AND ".join(where)) if where else ""

        con = self.db.duckdb_connection("all")
        try:
            total = con.execute(f"SELECT COUNT(*) FROM resources {clause}", params).fetchone()[0]
            items = self._rows(con, f"SELECT {', '.join(LIST_COLUMNS)} FROM resources {clause} "
                                    f"ORDER BY {sort} {order} NULLS LAST, resource_id LIMIT ? OFFSET ?",
                               params + [per_page, (page - 1) * per_page])
            facets = self.facets(con)
        finally:
            con.close()
        return {"items": items, "total": total, "page": page, "per_page": per_page,
                "pages": max((total + per_page - 1) // per_page, 1), "sort": sort, "order": order.lower(),
                "facets": facets}
