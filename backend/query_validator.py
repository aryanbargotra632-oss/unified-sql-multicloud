"""SQL validation and static analysis (SQLGlot).

Pipeline for every user query
-----------------------------
1. empty / oversize check
2. parse with SQLGlot (user's dialect) - syntax errors are reported with position
3. exactly ONE statement
4. statement must be a read-only query (SELECT / WITH / UNION). DROP, DELETE,
   UPDATE, INSERT, ALTER, CREATE, ATTACH, DETACH, PRAGMA ... are rejected,
   including when they are nested inside a query
5. no file / system table-functions (read_csv, glob, duckdb_settings ...)
6. every referenced table must exist for the selected provider scope
7. static analysis: tables, joins, aggregates, CTEs, cross-database detection

Column validation happens when DuckDB binds the query (see query_engine).
"""
import difflib

import duckdb
import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError, TokenError

from backend import unified_schema as us
from backend.errors import AppError

SUPPORTED_DIALECTS = ("duckdb", "sqlite", "postgres", "mysql")

SCOPE_LABELS = {"all": "All Providers", "aws": "AWS Only", "azure": "Azure Only"}

READ_ONLY_HINT = ("This prototype is read-only: only SELECT queries (including WITH / CTE, JOINs, "
                  "UNION and subqueries) are allowed.")


def _cls(*names):
    return tuple(getattr(exp, n) for n in names if hasattr(exp, n))


_FORBIDDEN_NODES = [
    (_cls("Drop"), "DROP"), (_cls("Delete"), "DELETE"), (_cls("Update"), "UPDATE"), (_cls("Insert"), "INSERT"),
    (_cls("Alter", "AlterTable", "AlterColumn"), "ALTER"), (_cls("Create"), "CREATE"),
    (_cls("Attach"), "ATTACH"), (_cls("Detach"), "DETACH"), (_cls("Pragma"), "PRAGMA"), (_cls("Copy"), "COPY"),
    (_cls("Merge"), "MERGE"), (_cls("TruncateTable"), "TRUNCATE"), (_cls("Set"), "SET"), (_cls("Use"), "USE"),
    (_cls("Transaction", "Commit", "Rollback"), "TRANSACTION"), (_cls("Describe"), "DESCRIBE"),
    (_cls("Show"), "SHOW"), (_cls("Grant"), "GRANT"), (_cls("Analyze"), "ANALYZE"),
]
_FORBIDDEN_FLAT = tuple(c for classes, _ in _FORBIDDEN_NODES for c in classes)

_DENIED_FUNCTIONS = {"glob", "getenv", "current_setting", "query", "query_table", "load_extension",
                     "install_extension", "sniff_csv", "summary", "checkpoint", "force_checkpoint",
                     "version", "current_database", "current_schema", "current_schemas"}
_DENIED_PREFIXES = ("read_", "write_", "duckdb_", "pragma_", "sqlite_", "parquet_", "iceberg_", "delta_",
                    "pg_", "glob_", "http", "s3_")


class ValidationResult:
    def __init__(self, sql, execution_sql, analysis, dialect, transpiled):
        self.sql = sql
        self.execution_sql = execution_sql
        self.analysis = analysis
        self.dialect = dialect
        self.transpiled = transpiled


# ----------------------------------------------------------------- helpers
def _keyword_for(node):
    for classes, kw in _FORBIDDEN_NODES:
        if classes and isinstance(node, classes):
            return kw
    if isinstance(node, exp.Command):
        return str(node.this).upper() or "THIS"
    return type(node).__name__.upper()


def _forbidden(keyword):
    return AppError("forbidden_statement",
                    f"{keyword} statements are not allowed. {READ_ONLY_HINT}", 403,
                    hint="Rewrite the query as a SELECT statement.")


def _duckdb_parse_message(sql):
    """Ask DuckDB's own parser about a statement SQLGlot could not parse.
    Returns (accepted_by_duckdb, error_message)."""
    con = duckdb.connect(":memory:")
    try:
        con.extract_statements(sql)
        return True, ""
    except Exception as exc:
        text = str(exc).replace("Parser Error: ", "")
        lines = [ln for ln in text.splitlines() if ln.strip()]
        return False, " ".join(lines[:2])[:300]
    finally:
        con.close()


def _syntax_error(sql, exc):
    accepted, msg = _duckdb_parse_message(sql)
    if accepted:  # valid DuckDB SQL that SQLGlot's parser does not understand
        return AppError("unsupported_sql",
                        "This SQL construct is valid for DuckDB but is not supported by the query validator yet.",
                        422, hint="Try rewriting it with standard SQL (SELECT / JOIN / WHERE / GROUP BY).")
    if not msg and getattr(exc, "errors", None):
        e = exc.errors[0]
        where = f" (line {e.get('line')}, column {e.get('col')})" if e.get("line") else ""
        near = f" near '{e.get('highlight')}'" if e.get("highlight") else ""
        msg = f"{e.get('description', 'Invalid syntax')}{near}{where}"
    return AppError("syntax_error", f"SQL syntax error: {msg or 'the query could not be parsed.'}", 400,
                    hint="Check keywords, commas, quotes and parentheses.")


def _candidates(scope, native):
    names = list(us.UNIFIED_TABLE_NAMES)
    for p in (us.VALID_SCOPES[1:] if scope == "all" else (scope,)):
        names += [f"{p}.{t}" for t in native.get(p, [])]
    return names


def _suggest(written, scope, native):
    cands = _candidates(scope, native)
    low = {c.lower(): c for c in cands}
    out = difflib.get_close_matches(written.lower(), list(low), n=3, cutoff=0.55)
    out = [low[o] for o in out]
    bare = written.split(".")[-1].lower()
    for c in cands:  # e.g. user typed ec2_instances -> aws.ec2_instances
        if c.lower().endswith("." + bare) and c not in out:
            out.insert(0, c)
    return out[:3]


def _resolve_tables(root, scope, native):
    cte_names = {c.alias_or_name.lower() for c in root.find_all(exp.CTE)}
    resolved, invalid = [], []
    for t in root.find_all(exp.Table):
        if not isinstance(t.this, exp.Identifier):
            raise AppError("unsupported_sql",
                           "Table functions (such as read_csv or range) are not supported in this prototype.",
                           403, hint="Query the unified tables or aws.* / azure.* tables instead.")
        name, schema, catalog = t.name.lower(), (t.db or "").lower(), (t.catalog or "").lower()
        written = ".".join(p for p in (t.catalog, t.db, t.name) if p)
        if catalog:
            invalid.append((written, "Three-part table names are not supported. Use provider.table, e.g. aws.ec2_instances."))
            continue
        if not schema:
            if name in cte_names or name in us.UNIFIED_TABLE_NAMES:
                resolved.append(name if name not in cte_names else None)
                continue
            if scope != "all" and name in native.get(scope, []):
                resolved.append(f"{scope}.{name}")
                continue
            invalid.append((written, None))
            continue
        if schema in us.VALID_SCOPES[1:]:
            if scope != "all" and schema != scope:
                raise AppError("provider_unavailable",
                               f"The {us.PROVIDER_LABELS[schema]} data source is not available while "
                               f"'{SCOPE_LABELS[scope]}' is selected.", 400,
                               hint="Switch the provider selector to 'All Providers' to query both clouds.")
            if name in native.get(schema, []):
                resolved.append(f"{schema}.{name}")
            else:
                invalid.append((written, None))
            continue
        invalid.append((written, None))

    if invalid:
        first, special = invalid[0]
        if special:
            raise AppError("invalid_table", special, 400)
        sugg = _suggest(first, scope, native)
        names = ", ".join(f"'{w}'" for w, _ in invalid)
        msg = f"Table {names} does not exist." if len(invalid) == 1 else f"Tables {names} do not exist."
        hint = f"Did you mean: {', '.join(sugg)}?" if sugg else \
            "Open the Schema browser in the editor to see the available tables."
        raise AppError("invalid_table", msg, 400, hint=hint)
    return sorted({r for r in resolved if r})


def _has_subquery(root):
    for sel in root.find_all(exp.Select):
        if sel is root:
            continue
        p = sel.parent
        while p is not None:
            if isinstance(p, exp.CTE):
                break
            if isinstance(p, (exp.Subquery, exp.Exists, exp.In)):
                return True
            p = p.parent
    return False


def _analyse(root, tables):
    joins = []
    for j in root.find_all(exp.Join):
        kind = " ".join(x for x in (j.side, j.kind) if x).upper() or "INNER"
        joins.append(kind)
    providers = {t.split(".")[0] for t in tables if "." in t}
    unified = [t for t in tables if "." not in t]
    cross_db = {"aws", "azure"} <= providers
    has_cte = root.find(exp.CTE) is not None
    has_union = isinstance(root, exp.SetOperation) if hasattr(exp, "SetOperation") else isinstance(root, exp.Union)
    has_union = has_union or root.find(exp.Union) is not None
    has_agg = root.find(exp.AggFunc) is not None
    has_group = root.find(exp.Group) is not None
    has_subq = _has_subquery(root)
    has_case = root.find(exp.Case) is not None

    features = []
    if joins:
        features.append("JOIN")
    if has_agg or has_group:
        features.append("AGGREGATE")
    if has_group:
        features.append("GROUP BY")
    if root.find(exp.Having):
        features.append("HAVING")
    if has_cte:
        features.append("CTE")
    if has_union:
        features.append("UNION")
    if has_subq:
        features.append("SUBQUERY")
    if has_case:
        features.append("CASE")
    if root.find(exp.Distinct):
        features.append("DISTINCT")
    if root.find(exp.Order):
        features.append("ORDER BY")
    if root.find(exp.Limit):
        features.append("LIMIT")
    if cross_db:
        features.append("CROSS-DATABASE")

    if cross_db:
        qtype = "Cross-Database JOIN" if joins else "Cross-Database Query"
    elif has_cte:
        qtype = "CTE"
    elif has_union:
        qtype = "UNION"
    elif joins:
        qtype = "JOIN"
    elif has_subq:
        qtype = "Subquery"
    elif has_agg or has_group:
        qtype = "Aggregation"
    else:
        qtype = "SELECT"

    return {
        "statement_type": "WITH (CTE)" if has_cte else ("UNION" if has_union else "SELECT"),
        "query_type": qtype,
        "tables": tables,
        "databases": sorted(providers) + (["unified"] if unified else []),
        "cross_database": cross_db,
        "joins": joins,
        "join_count": len(joins),
        "features": features,
    }


# -------------------------------------------------------------------- API
def validate_sql(sql, scope="all", dialect="duckdb", native_tables=None, max_length=20000):
    """Validate and analyse ``sql``. Raises :class:`AppError` for anything unsafe or invalid."""
    if scope not in us.VALID_SCOPES:
        raise AppError("invalid_provider", f"Unknown provider selection '{scope}'.", 400)
    if dialect not in SUPPORTED_DIALECTS:
        raise AppError("invalid_dialect", f"Unsupported SQL dialect '{dialect}'. Choose one of: "
                       + ", ".join(SUPPORTED_DIALECTS) + ".", 400)
    if sql is None or not str(sql).strip():
        raise AppError("empty_query", "The query is empty. Type a SQL query or load a sample query.", 400)
    sql = str(sql).strip()
    if len(sql) > max_length:
        raise AppError("query_too_long", f"The query is longer than {max_length} characters.", 400)
    native_tables = native_tables or {"aws": [], "azure": []}

    try:
        parsed = sqlglot.parse(sql, read=dialect)
    except (ParseError, TokenError) as exc:
        raise _syntax_error(sql, exc)
    statements = [s for s in parsed if s is not None and type(s).__name__ != "Semicolon"]
    if not statements:
        raise AppError("empty_query", "The query contains only comments. Type a SQL query.", 400)
    if len(statements) > 1:
        raise AppError("multiple_statements",
                       "Multiple SQL statements are not allowed. Run one statement at a time.", 403,
                       hint="Remove the extra statement(s) after the semicolon.")
    root = statements[0]

    # statement must be a read-only query
    if not isinstance(root, exp.Query):
        raise _forbidden(_keyword_for(root))
    for node in root.walk():
        node = node[0] if isinstance(node, tuple) else node
        if isinstance(node, _FORBIDDEN_FLAT) or isinstance(node, exp.Command):
            raise _forbidden(_keyword_for(node))

    # no file/system access
    for fn in root.find_all(exp.Func):
        name = (fn.name if isinstance(fn, exp.Anonymous) else fn.sql_name() or "").lower()
        if type(fn).__name__.startswith("Read") or name in _DENIED_FUNCTIONS or name.startswith(_DENIED_PREFIXES):
            raise AppError("forbidden_function", f"The function '{name}' is not allowed in this prototype.", 403,
                           hint="System and file-access functions are disabled for security.")

    tables = _resolve_tables(root, scope, native_tables)
    analysis = _analyse(root, tables)

    transpiled = dialect != "duckdb"
    try:
        execution_sql = root.sql(dialect="duckdb") if transpiled else sql.rstrip().rstrip(";").strip()
    except Exception:
        raise AppError("unsupported_sql", f"This {dialect} query could not be translated to the engine dialect.", 422)
    return ValidationResult(sql, execution_sql, analysis, dialect, transpiled)


def format_sql(sql, dialect="duckdb"):
    if sql is None or not str(sql).strip():
        raise AppError("empty_query", "Nothing to format - the editor is empty.", 400)
    if dialect not in SUPPORTED_DIALECTS:
        dialect = "duckdb"
    try:
        parts = sqlglot.transpile(str(sql), read=dialect, write=dialect, pretty=True)
    except (ParseError, TokenError) as exc:
        raise _syntax_error(str(sql), exc)
    return ";\n\n".join(parts) + ";"
