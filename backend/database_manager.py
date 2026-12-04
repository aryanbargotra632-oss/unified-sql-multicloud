"""Physical database access.

Responsibilities
----------------
* locate / initialise the three SQLite files (aws.db, azure.db, history.db)
* open read-only SQLite connections (used for introspection and health checks)
* build a **fresh, locked-down DuckDB connection per query** in which both
  SQLite databases are attached and the unified views exist

How DuckDB reaches the SQLite files
-----------------------------------
Primary mode ("extension"): DuckDB's ``sqlite`` extension ATTACHes both files
read-only, so ``aws.ec2_instances`` and ``azure.cloud_accounts`` are real tables
that DuckDB can join in one query.

Fallback mode ("snapshot"): if the extension cannot be installed (for example a
server without internet access during first start), the same tables are copied
into DuckDB schemas named ``aws`` and ``azure`` for the duration of one query.
The SQL users write is identical in both modes. The active mode is reported by
``/api/health`` and shown on the Settings page.
"""
import logging
import os
import sqlite3
import threading
import time
from contextlib import contextmanager

import duckdb

from backend import unified_schema as us
from backend.errors import AppError

log = logging.getLogger("multicloud.db")

PROVIDERS = ("aws", "azure")
SQLITE_TYPE_MAP = {"INTEGER": "BIGINT", "INT": "BIGINT", "REAL": "DOUBLE", "FLOAT": "DOUBLE",
                   "DOUBLE": "DOUBLE", "NUMERIC": "DOUBLE", "TEXT": "VARCHAR"}


def _q(path):
    return path.replace("'", "''")


def _literal(v):
    if v is None:
        return "NULL"
    if isinstance(v, bool):
        return "1" if v else "0"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        return repr(v) if v == v and v not in (float("inf"), float("-inf")) else "NULL"
    if isinstance(v, (bytes, bytearray)):
        v = v.decode("utf-8", "replace")
    return "'" + str(v).replace("'", "''") + "'"


class DatabaseManager:
    def __init__(self, config):
        self.cfg = config
        self.paths = {"aws": config.AWS_DB_PATH, "azure": config.AZURE_DB_PATH, "history": config.HISTORY_DB_PATH}
        self.attach_mode = "snapshot"
        self.attach_reason = "not initialised"
        self.lockdown_ok = False
        self._init_lock = threading.Lock()
        self._ready = False

    # ------------------------------------------------------------- startup
    def initialize(self):
        """Create missing databases (never overwrites) and pick the DuckDB attach mode."""
        with self._init_lock:
            from database.initialize import initialize_all
            os.makedirs(self.cfg.DATA_DIR, exist_ok=True)
            lock_fh = open(os.path.join(self.cfg.DATA_DIR, ".init.lock"), "w")
            try:
                try:  # serialise first-run creation when several workers start together
                    import fcntl
                    fcntl.flock(lock_fh, fcntl.LOCK_EX)
                except ImportError:  # Windows: single-process dev server, no lock needed
                    pass
                initialize_all(self.cfg.DATA_DIR, log=lambda m: log.info(m))
            finally:
                lock_fh.close()
            self._detect_attach_mode()
            self._ready = True
        return self.runtime_info()

    def _detect_attach_mode(self):
        os.makedirs(self.cfg.DUCKDB_EXTENSION_DIR, exist_ok=True)
        if self.cfg.DUCKDB_FORCE_SNAPSHOT:
            self.attach_mode, self.attach_reason = "snapshot", "forced by DUCKDB_FORCE_SNAPSHOT=1"
        else:
            try:
                probe = self._raw_connect()
                self._load_sqlite_extension(probe)
                probe.execute(f"ATTACH '{_q(self.paths['aws'])}' AS probe_aws (TYPE sqlite, READ_ONLY)")
                probe.execute("SELECT COUNT(*) FROM probe_aws.cloud_accounts").fetchone()
                probe.close()
                self.attach_mode, self.attach_reason = "extension", "DuckDB sqlite extension loaded"
            except Exception as exc:  # no network / extension missing / unsupported platform
                self.attach_mode = "snapshot"
                self.attach_reason = f"sqlite extension unavailable ({type(exc).__name__}); using in-memory snapshot fallback"
                log.warning(self.attach_reason)
        # Can we safely disable DuckDB's file access after attaching? Probe it.
        self.lockdown_ok = True
        try:
            con = self.duckdb_connection("all")
            con.execute("SELECT COUNT(*) FROM resources").fetchone()
            con.close()
        except Exception as exc:
            log.warning("external-access lockdown probe failed (%s); validator-only protection active", exc)
            self.lockdown_ok = False

    def runtime_info(self):
        return {"attach_mode": self.attach_mode, "attach_reason": self.attach_reason,
                "lockdown": self.lockdown_ok, "duckdb_version": duckdb.__version__,
                "sqlite_version": sqlite3.sqlite_version}

    # ----------------------------------------------------------- sqlite side
    def path_for(self, key):
        if key not in self.paths:
            raise AppError("invalid_database", f"Unknown database '{key}'.", 400)
        return self.paths[key]

    def exists(self, key):
        return os.path.isfile(self.path_for(key))

    def _require_file(self, key):
        if not self.exists(key):
            label = us.PROVIDER_LABELS.get(key, key)
            raise AppError("database_not_found",
                           f"The {label} database file ({os.path.basename(self.paths[key])}) was not found.",
                           503, hint="Run 'python database/initialize.py' to create the sample databases.")

    @contextmanager
    def sqlite_ro(self, key):
        """Read-only SQLite connection (introspection, health checks)."""
        self._require_file(key)
        try:
            conn = sqlite3.connect(f"file:{self.paths[key]}?mode=ro", uri=True, timeout=5)
        except sqlite3.Error as exc:
            raise AppError("database_connection_failed", f"Could not open the {key} database: {exc}", 503)
        try:
            conn.row_factory = sqlite3.Row
            yield conn
        finally:
            conn.close()

    def native_tables(self, key):
        """{table: {'columns': [...], 'foreign_keys': [...]}} read live from SQLite."""
        out = {}
        with self.sqlite_ro(key) as conn:
            names = [r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
            for t in names:
                cols = [{"name": r["name"], "type": (r["type"] or "TEXT").upper(), "pk": bool(r["pk"]),
                         "notnull": bool(r["notnull"])} for r in conn.execute(f'PRAGMA table_info("{t}")')]
                fks = [{"column": r["from"], "ref_table": r["table"], "ref_column": r["to"]}
                       for r in conn.execute(f'PRAGMA foreign_key_list("{t}")')]
                out[t] = {"columns": cols, "foreign_keys": fks}
        return out

    def native_table_names(self, key):
        with self.sqlite_ro(key) as conn:
            return [r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]

    def check(self, key):
        """Connectivity test for one database (used by the Providers page and /api/health)."""
        info = {"key": key, "file": os.path.basename(self.paths[key]), "exists": self.exists(key)}
        if not info["exists"]:
            info.update(status="missing", message="Database file not found.")
            return info
        t0 = time.perf_counter()
        try:
            with self.sqlite_ro(key) as conn:
                conn.execute("SELECT 1").fetchone()
                quick = conn.execute("PRAGMA quick_check").fetchone()[0]
                tables = [r[0] for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
                rows = {t: conn.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0] for t in tables}
            info.update(status="connected" if quick == "ok" else "degraded", integrity=quick,
                        table_count=len(tables), tables=rows, total_rows=sum(rows.values()),
                        size_kb=round(os.path.getsize(self.paths[key]) / 1024, 1),
                        latency_ms=round((time.perf_counter() - t0) * 1000, 2))
            info["message"] = "Connection successful." if quick == "ok" else f"Integrity check reported: {quick}"
        except AppError as exc:
            info.update(status="error", message=exc.message)
        except Exception as exc:
            info.update(status="error", message=f"Connection failed: {exc}")
        return info

    # ---------------------------------------------------------------- duckdb
    def _raw_connect(self):
        return duckdb.connect(":memory:", config={
            "extension_directory": self.cfg.DUCKDB_EXTENSION_DIR,
            "autoinstall_known_extensions": "false",
            "autoload_known_extensions": "false",
            "memory_limit": self.cfg.DUCKDB_MEMORY_LIMIT,
            "threads": str(self.cfg.DUCKDB_THREADS),
        })

    def _load_sqlite_extension(self, con):
        try:
            con.execute("LOAD sqlite")
        except Exception:
            con.execute("INSTALL sqlite")
            con.execute("LOAD sqlite")

    def _attach_extension(self, con, providers):
        self._load_sqlite_extension(con)
        for p in providers:
            con.execute(f"ATTACH '{_q(self.paths[p])}' AS {p} (TYPE sqlite, READ_ONLY)")

    def _attach_snapshot(self, con, providers):
        for p in providers:
            con.execute(f"CREATE SCHEMA {p}")
            sq = sqlite3.connect(f"file:{self.paths[p]}?mode=ro", uri=True)
            try:
                tables = [r[0] for r in sq.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
                for t in tables:
                    cols = sq.execute(f'PRAGMA table_info("{t}")').fetchall()
                    ddl = ", ".join(f'"{c[1]}" {SQLITE_TYPE_MAP.get((c[2] or "TEXT").upper(), "VARCHAR")}' for c in cols)
                    con.execute(f'CREATE TABLE {p}."{t}" ({ddl})')
                    rows = sq.execute(f'SELECT * FROM "{t}"').fetchall()
                    for i in range(0, len(rows), 400):
                        values = ", ".join("(" + ", ".join(_literal(v) for v in r) + ")" for r in rows[i:i + 400])
                        con.execute(f'INSERT INTO {p}."{t}" VALUES {values}')
            finally:
                sq.close()

    def duckdb_connection(self, scope="all"):
        """Fresh DuckDB connection with the requested provider data sources and unified views."""
        if scope not in us.VALID_SCOPES:
            raise AppError("invalid_provider", f"Unknown provider selection '{scope}'. Use all, aws or azure.", 400)
        providers = list(PROVIDERS) if scope == "all" else [scope]
        for p in providers:
            self._require_file(p)

        con = self._raw_connect()
        try:
            if self.attach_mode == "extension":
                try:
                    self._attach_extension(con, providers)
                except Exception as exc:
                    log.warning("extension attach failed (%s) - falling back to snapshot for this query", exc)
                    con.close()
                    con = self._raw_connect()
                    self._attach_snapshot(con, providers)
            else:
                self._attach_snapshot(con, providers)

            for _, ddl in us.build_view_ddl(scope):
                con.execute(ddl)
            if scope != "all":  # provider-only mode: native tables are usable without a prefix
                for table in self.native_table_names(scope):
                    if table not in us.UNIFIED_TABLE_NAMES:
                        con.execute(f'CREATE VIEW "{table}" AS SELECT * FROM {scope}."{table}"')
            if self.lockdown_ok:
                con.execute("SET enable_external_access = false")
                con.execute("SET lock_configuration = true")
            return con
        except AppError:
            con.close()
            raise
        except Exception as exc:
            con.close()
            raise AppError("database_connection_failed",
                           "Could not connect the cloud data sources to the query engine.", 503,
                           hint="Check that the database files exist and are readable.",
                           details=str(exc)[:300])
