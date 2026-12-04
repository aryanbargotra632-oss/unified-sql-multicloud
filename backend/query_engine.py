"""SQL execution engine.

Validates a query (SQLGlot), runs it for real in DuckDB against the attached
SQLite databases, and converts the output into JSON-safe data. Nothing is
simulated: every row returned comes from aws.db / azure.db.

Safety layers (defence in depth)
--------------------------------
1. SQLGlot AST validation          - read-only, one statement, known tables
2. DuckDB statement-type check     - DuckDB itself must classify it as SELECT
3. Read-only attach + no file I/O  - SQLite files attached READ_ONLY, external access disabled
4. Resource limits                 - timeout (interrupt), memory limit, row cap
5. Friendly errors                 - DuckDB errors are translated, never leaked as tracebacks
"""
import datetime as dt
import decimal
import difflib
import logging
import math
import re
import threading
import time

import duckdb

from backend import query_validator as qv
from backend.errors import AppError

log = logging.getLogger("multicloud.engine")


def to_json_value(v):
    if v is None or isinstance(v, (bool, int, str)):
        return v
    if isinstance(v, float):
        return None if (math.isnan(v) or math.isinf(v)) else v
    if isinstance(v, decimal.Decimal):
        return float(v)
    if isinstance(v, (dt.datetime, dt.date, dt.time)):
        return v.isoformat()
    if isinstance(v, (bytes, bytearray)):
        return v.hex()
    if isinstance(v, (list, tuple)):
        return [to_json_value(x) for x in v]
    if isinstance(v, dict):
        return {str(k): to_json_value(x) for k, x in v.items()}
    return str(v)


def _first_line(exc):
    text = str(exc).strip()
    for prefix in ("Binder Error: ", "Catalog Error: ", "Parser Error: ", "Conversion Error: ",
                   "Invalid Input Error: ", "Out of Memory Error: ", "Not implemented Error: "):
        text = text.replace(prefix, "")
    return [ln for ln in text.splitlines() if ln.strip()][0][:300] if text else "unknown error"


def translate_duckdb_error(exc, timed_out=False, timeout=10):
    """Turn a DuckDB exception into a friendly AppError."""
    if timed_out or isinstance(exc, duckdb.InterruptException):
        return AppError("query_timeout", f"The query took longer than {timeout} seconds and was cancelled.", 408,
                        hint="Add a WHERE filter or LIMIT, or avoid joining large tables without a join condition.")
    msg = str(exc)

    m = re.search(r'Referenced column "([^"]+)" not found', msg) or \
        re.search(r'does not have a column named "([^"]+)"', msg)
    if m:
        col = m.group(1)
        cands = re.findall(r'"([^"]+)"', msg.split("Candidate bindings:")[1].split("\n")[0]) \
            if "Candidate bindings:" in msg else []
        cands = [c.split(".")[-1] for c in cands]
        close = difflib.get_close_matches(col.lower(), [c.lower() for c in cands], n=3, cutoff=0.4) or cands[:4]
        hint = f"Did you mean: {', '.join(close)}?" if close else "Check the column names in the Schema browser."
        return AppError("invalid_column", f"Column '{col}' does not exist in the selected table(s).", 400, hint=hint)

    m = re.search(r'Ambiguous reference to column name "([^"]+)"', msg)
    if m:
        return AppError("ambiguous_column", f"Column '{m.group(1)}' exists in more than one table.", 400,
                        hint="Prefix it with a table alias, e.g. a." + m.group(1))
    m = re.search(r'column "([^"]+)" must appear in the GROUP BY', msg)
    if m:
        return AppError("invalid_aggregate",
                        f"Column '{m.group(1)}' must appear in the GROUP BY clause or be used in an aggregate function.",
                        400)
    m = re.search(r'Scalar Function with name ([^\s]+) does not exist', msg) or \
        re.search(r'Aggregate Function with name ([^\s]+) does not exist', msg)
    if m:
        return AppError("unknown_function", f"The function '{m.group(1)}' is not available.", 400,
                        hint="Check the function name. DuckDB supports most standard SQL functions.")
    if isinstance(exc, duckdb.ParserException):
        return AppError("syntax_error", f"SQL syntax error: {_first_line(exc)}", 400)
    if isinstance(exc, duckdb.CatalogException):
        return AppError("invalid_table", f"Table or object not found: {_first_line(exc)}", 400)
    if isinstance(exc, duckdb.ConversionException):
        return AppError("type_error", f"Data type mismatch: {_first_line(exc)}", 400,
                        hint="Check that you compare numbers with numbers and text with text.")
    if isinstance(exc, duckdb.OutOfMemoryException):
        return AppError("resource_limit", "The query needed more memory than this prototype allows.", 400,
                        hint="Add filters or a LIMIT clause.")
    if isinstance(exc, duckdb.BinderException):
        return AppError("invalid_query", f"Invalid query: {_first_line(exc)}", 400)
    if isinstance(exc, duckdb.NotImplementedException):
        return AppError("unsupported_sql", f"This SQL feature is not supported: {_first_line(exc)}", 422)
    if isinstance(exc, duckdb.PermissionException):
        return AppError("forbidden_function", "That operation is not permitted in this prototype.", 403)
    if isinstance(exc, duckdb.InvalidInputException) or isinstance(exc, duckdb.Error):
        return AppError("execution_error", f"The query could not be executed: {_first_line(exc)}", 400)
    return AppError("internal_error", "Something went wrong while running the query.", 500)


class QueryEngine:
    def __init__(self, db_manager, config):
        self.db = db_manager
        self.cfg = config

    # ------------------------------------------------------------ helpers
    def _native(self):
        return {p: self.db.native_table_names(p) if self.db.exists(p) else [] for p in ("aws", "azure")}

    def static_validate(self, sql, scope="all", dialect="duckdb"):
        return qv.validate_sql(sql, scope, dialect, self._native(), self.cfg.MAX_SQL_LENGTH)

    def validate(self, sql, scope="all", dialect="duckdb"):
        """Static validation + DuckDB binding (catches unknown columns) without running the query."""
        vr = self.static_validate(sql, scope, dialect)
        con = self.db.duckdb_connection(scope)
        try:
            self._check_statement_type(con, vr.execution_sql)
            try:
                con.execute("EXPLAIN " + vr.execution_sql)
            except Exception as exc:
                raise translate_duckdb_error(exc, timeout=self.cfg.QUERY_TIMEOUT_SECONDS)
        finally:
            con.close()
        out = dict(vr.analysis)
        out.update(valid=True, dialect=dialect, transpiled=vr.transpiled,
                   executed_sql=vr.execution_sql if vr.transpiled else None)
        return out

    @staticmethod
    def _check_statement_type(con, execution_sql):
        try:
            stmts = con.extract_statements(execution_sql)
        except Exception as exc:
            raise translate_duckdb_error(exc)
        if len(stmts) != 1 or stmts[0].type != duckdb.StatementType.SELECT:
            raise AppError("forbidden_statement", "Only read-only SELECT queries are allowed. " + qv.READ_ONLY_HINT, 403)

    # ------------------------------------------------------------ execute
    def execute(self, sql, scope="all", dialect="duckdb", max_rows=None):
        """Run a user query. Returns a result dict; raises AppError on any failure."""
        max_rows = max_rows or self.cfg.MAX_RESULT_ROWS
        timeout = self.cfg.QUERY_TIMEOUT_SECONDS
        vr = self.static_validate(sql, scope, dialect)
        con = self.db.duckdb_connection(scope)
        fired = threading.Event()

        def _cancel():
            fired.set()
            try:
                con.interrupt()
            except Exception:
                pass

        timer = threading.Timer(timeout, _cancel)
        try:
            self._check_statement_type(con, vr.execution_sql)
            timer.start()
            t0 = time.perf_counter()
            try:
                cur = con.execute(vr.execution_sql)
                description = cur.description or []
                columns = [d[0] for d in description]
                types = [str(d[1]) for d in description]
                raw = cur.fetchmany(max_rows + 1)
            except AppError:
                raise
            except Exception as exc:
                raise translate_duckdb_error(exc, timed_out=fired.is_set(), timeout=timeout)
            duration_ms = (time.perf_counter() - t0) * 1000
        finally:
            timer.cancel()
            try:
                con.close()
            except Exception:
                pass

        truncated = len(raw) > max_rows
        raw = raw[:max_rows]
        rows = [[to_json_value(v) for v in r] for r in raw]
        return {
            "columns": columns,
            "column_types": types,
            "rows": rows,
            "row_count": len(rows),
            "truncated": truncated,
            "max_rows": max_rows,
            "duration_ms": round(duration_ms, 3),
            "query_type": vr.analysis["query_type"],
            "statement_type": vr.analysis["statement_type"],
            "features": vr.analysis["features"],
            "tables": vr.analysis["tables"],
            "cross_database": vr.analysis["cross_database"],
            "joins": vr.analysis["joins"],
            "provider_scope": scope,
            "dialect": dialect,
            "transpiled": vr.transpiled,
            "executed_sql": vr.execution_sql if vr.transpiled else None,
        }

    def format(self, sql, dialect="duckdb"):
        return qv.format_sql(sql, dialect)
