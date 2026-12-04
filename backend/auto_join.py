"""Auto JOIN query generator (used after the user confirms a detected relationship)."""
import re

import sqlglot

from backend.errors import AppError

JOIN_TYPES = {"INNER": "INNER JOIN", "LEFT": "LEFT JOIN", "RIGHT": "RIGHT JOIN",
              "FULL": "FULL OUTER JOIN", "FULL OUTER": "FULL OUTER JOIN"}
_SIMPLE = re.compile(r"^[a-z_][a-z0-9_]*$")
_RESERVED = {"order", "group", "end", "user", "select", "from", "where", "table", "column", "limit", "index", "offset"}


def _ident(name):
    return name if _SIMPLE.match(name) and name not in _RESERVED else '"' + name.replace('"', '""') + '"'


def generate_join(detector, left_db, left_table, right_db, right_table, join_type, pairs, limit=100):
    jt = JOIN_TYPES.get(str(join_type or "").upper().replace(" JOIN", "").strip())
    if not jt:
        raise AppError("invalid_join_type", "Join type must be INNER, LEFT, RIGHT or FULL OUTER.", 400)
    if not pairs or not isinstance(pairs, list):
        raise AppError("no_join_columns", "Select at least one matching column pair first.", 400)

    lcols, _ = detector.columns(left_db, left_table)
    rcols, _ = detector.columns(right_db, right_table)
    lnames, rnames = [c["name"] for c in lcols], [c["name"] for c in rcols]

    conditions = []
    for p in pairs:
        lc, rc = (p or {}).get("left"), (p or {}).get("right")
        if lc not in lnames:
            raise AppError("invalid_column", f"Column '{lc}' does not exist in {left_table}.", 400)
        if rc not in rnames:
            raise AppError("invalid_column", f"Column '{rc}' does not exist in {right_table}.", 400)
        conditions.append(f"a.{_ident(lc)} = b.{_ident(rc)}")

    lp = left_db if left_db != right_db else "left"
    rp = right_db if left_db != right_db else "right"
    if left_db == right_db and left_table != right_table:
        lp, rp = left_table, right_table
    shared = set(lnames) & set(rnames)
    select = []
    for n in lnames:
        select.append(f"a.{_ident(n)} AS {_ident(lp + '_' + n)}" if n in shared else f"a.{_ident(n)}")
    for n in rnames:
        select.append(f"b.{_ident(n)} AS {_ident(rp + '_' + n)}" if n in shared else f"b.{_ident(n)}")

    lref, rref = detector.table_ref(left_db, left_table), detector.table_ref(right_db, right_table)
    raw = (f"SELECT {', '.join(select)} FROM {lref} AS a {jt} {rref} AS b ON {' AND '.join(conditions)}")
    try:
        limit = int(limit or 0)
    except (TypeError, ValueError):
        raise AppError("invalid_limit", "LIMIT must be a number.", 400)
    if limit > 0:
        raw += f" LIMIT {min(limit, 100000)}"
    sql = sqlglot.parse_one(raw, read="duckdb").sql(dialect="duckdb", pretty=True) + ";"

    explain = {
        "INNER JOIN": "Only rows that have a match in both tables.",
        "LEFT JOIN": f"All rows from {lref}, plus matching rows from {rref} (NULL when there is no match).",
        "RIGHT JOIN": f"All rows from {rref}, plus matching rows from {lref} (NULL when there is no match).",
        "FULL OUTER JOIN": "All rows from both tables; NULLs where one side has no match.",
    }[jt]
    return {"sql": sql, "join_type": jt, "explanation": explain,
            "cross_database": left_db != right_db and {left_db, right_db} <= {"aws", "azure"},
            "recommended_scope": "all"}
