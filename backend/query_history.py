"""Persistent query history (history.db, SQLite)."""
import sqlite3
from datetime import datetime, timezone

from backend.errors import AppError


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


class QueryHistory:
    def __init__(self, path, max_rows=1000):
        self.path = path
        self.max_rows = max_rows

    def _conn(self):
        from database.initialize import HISTORY_SCHEMA
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.executescript(HISTORY_SCHEMA)  # CREATE IF NOT EXISTS - harmless when present
        return conn

    @staticmethod
    def _row(r):
        return {k: r[k] for k in r.keys()}

    def add(self, sql, scope, status, duration_ms=None, row_count=None, query_type=None,
            error_code=None, error_message=None, source="editor"):
        conn = self._conn()
        try:
            cur = conn.execute(
                "INSERT INTO query_history (sql_text, provider_scope, executed_at, duration_ms, row_count, status,"
                " query_type, error_code, error_message, source) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (sql, scope, _now(), None if duration_ms is None else round(duration_ms, 3), row_count, status,
                 query_type, error_code, error_message, source))
            new_id = cur.lastrowid
            conn.execute("DELETE FROM query_history WHERE id NOT IN "
                         "(SELECT id FROM query_history ORDER BY id DESC LIMIT ?)", (self.max_rows,))
            conn.commit()
            return new_id
        finally:
            conn.close()

    def list(self, q="", status="", page=1, per_page=25):
        page, per_page = max(int(page or 1), 1), min(max(int(per_page or 25), 1), 100)
        where, params = [], []
        if q:
            esc = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            where.append("(sql_text LIKE ? ESCAPE '\\' OR IFNULL(error_message,'') LIKE ? ESCAPE '\\' "
                         "OR IFNULL(query_type,'') LIKE ? ESCAPE '\\')")
            params += [f"%{esc}%"] * 3
        if status in ("success", "failed"):
            where.append("status = ?")
            params.append(status)
        clause = ("WHERE " + " AND ".join(where)) if where else ""
        conn = self._conn()
        try:
            total = conn.execute(f"SELECT COUNT(*) FROM query_history {clause}", params).fetchone()[0]
            rows = conn.execute(f"SELECT * FROM query_history {clause} ORDER BY id DESC LIMIT ? OFFSET ?",
                                params + [per_page, (page - 1) * per_page]).fetchall()
            summary = conn.execute("SELECT COUNT(*), SUM(status='success'), SUM(status='failed'), "
                                   "AVG(CASE WHEN status='success' THEN duration_ms END) FROM query_history").fetchone()
            return {"items": [self._row(r) for r in rows], "total": total, "page": page, "per_page": per_page,
                    "pages": max((total + per_page - 1) // per_page, 1),
                    "summary": {"total": summary[0] or 0, "success": summary[1] or 0, "failed": summary[2] or 0,
                                "avg_duration_ms": round(summary[3], 2) if summary[3] is not None else None}}
        finally:
            conn.close()

    def get(self, entry_id):
        conn = self._conn()
        try:
            r = conn.execute("SELECT * FROM query_history WHERE id = ?", (entry_id,)).fetchone()
        finally:
            conn.close()
        if not r:
            raise AppError("history_not_found", "That history entry no longer exists.", 404)
        return self._row(r)

    def delete(self, entry_id):
        conn = self._conn()
        try:
            n = conn.execute("DELETE FROM query_history WHERE id = ?", (entry_id,)).rowcount
            conn.commit()
        finally:
            conn.close()
        if not n:
            raise AppError("history_not_found", "That history entry no longer exists.", 404)

    def clear(self):
        conn = self._conn()
        try:
            n = conn.execute("DELETE FROM query_history").rowcount
            conn.commit()
            return n
        finally:
            conn.close()
