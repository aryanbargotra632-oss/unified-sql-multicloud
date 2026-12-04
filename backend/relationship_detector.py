"""Relationship detection between two tables (powers the Auto JOIN Builder).

Same column *name* is only a clue, never proof. For every plausible column
pair this module measures real evidence in the data:

* name similarity  - exact / synonym / fuzzy
* value overlap    - how many distinct values really occur on both sides
* key-ness         - is the column unique on either side (an id) or categorical
* declared FK      - foreign keys declared inside one SQLite database

and returns a ranked list with a confidence level, human-readable reasons and
warnings. The user always confirms the match before SQL is generated.
"""
import re
from difflib import SequenceMatcher

from backend import unified_schema as us
from backend.errors import AppError

DB_LABELS = {"aws": "AWS (aws.db)", "azure": "Azure (azure.db)", "unified": "Unified logical layer"}

_SYNONYMS = {"location": "region", "vnet": "vpc", "subscription": "account", "vm": "instance",
             "bucket": "resource", "blob": "resource", "container": "resource", "instance": "resource",
             "created": "created_at", "date": "at"}
_NUMERIC = {"INTEGER", "INT", "BIGINT", "REAL", "DOUBLE", "FLOAT", "NUMERIC", "SMALLINT"}


def _category(sql_type):
    t = (sql_type or "").upper().split("(")[0]
    if t in _NUMERIC:
        return "number"
    if t == "DATE" or "TIME" in t:
        return "date"
    return "text"


def _norm(name):
    toks = [_SYNONYMS.get(t, t) for t in re.split(r"[_\s]+", name.lower()) if t]
    return "_".join(toks)


def _name_score(a, b):
    la, lb = a.lower(), b.lower()
    if la == lb:
        return 1.0, "Same column name"
    if _norm(la) == _norm(lb):
        return 0.8, "Equivalent names (e.g. vpc ~ vnet, location ~ region)"
    ratio = SequenceMatcher(None, la, lb).ratio()
    if ratio >= 0.78:
        return round(ratio * 0.7, 2), "Similar column names"
    return 0.0, ""


def _qi(name):
    return '"' + name.replace('"', '""') + '"'


class RelationshipDetector:
    def __init__(self, db_manager):
        self.db = db_manager

    # ---------------------------------------------------------- catalogue
    def catalog(self):
        out = []
        for key in ("aws", "azure"):
            tables = []
            if self.db.exists(key):
                for t, meta in self.db.native_tables(key).items():
                    tables.append({"name": t, "columns": len(meta["columns"])})
            out.append({"key": key, "label": DB_LABELS[key], "available": self.db.exists(key), "tables": tables})
        out.append({"key": "unified", "label": DB_LABELS["unified"], "available": True,
                    "tables": [{"name": n, "columns": len(s["columns"])} for n, s in us.UNIFIED_TABLES.items()]})
        return out

    def columns(self, database, table):
        """[{name, type, category, pk}] + foreign keys, validated against the live catalogue."""
        if database == "unified":
            spec = us.UNIFIED_TABLES.get(table)
            if not spec:
                raise AppError("invalid_table", f"'{table}' is not a unified table.", 400)
            return ([{"name": c, "type": t, "category": _category(t), "pk": False} for c, t, _ in spec["columns"]], [])
        if database not in ("aws", "azure"):
            raise AppError("invalid_database", f"Unknown database '{database}'.", 400)
        native = self.db.native_tables(database)
        if table not in native:
            raise AppError("invalid_table", f"Table '{table}' does not exist in the {database} database.", 400)
        cols = [{"name": c["name"], "type": c["type"], "category": _category(c["type"]), "pk": c["pk"]}
                for c in native[table]["columns"]]
        return cols, native[table]["foreign_keys"]

    @staticmethod
    def table_ref(database, table):
        return table if database == "unified" else f"{database}.{table}"

    # ----------------------------------------------------------- detection
    def detect(self, left_db, left_table, right_db, right_table):
        lcols, lfks = self.columns(left_db, left_table)
        rcols, rfks = self.columns(right_db, right_table)
        lref, rref = self.table_ref(left_db, left_table), self.table_ref(right_db, right_table)

        declared = set()
        if left_db == right_db and left_db != "unified":
            for fk in lfks:
                if fk["ref_table"] == right_table:
                    declared.add((fk["column"], fk["ref_column"]))
            for fk in rfks:
                if fk["ref_table"] == left_table:
                    declared.add((fk["ref_column"], fk["column"]))

        pairs = []
        for lc in lcols:
            for rc in rcols:
                if lc["category"] != rc["category"]:
                    continue
                score, why = _name_score(lc["name"], rc["name"])
                is_fk = (lc["name"], rc["name"]) in declared
                if score >= 0.6 or is_fk:
                    pairs.append((lc, rc, score, why, is_fk))
        pairs.sort(key=lambda p: -p[2])
        pairs = pairs[:16]

        candidates = []
        con = self.db.duckdb_connection("all")
        try:
            for lc, rc, name_score, name_reason, is_fk in pairs:
                candidates.append(self._measure(con, lref, rref, lc, rc, name_score, name_reason, is_fk))
        finally:
            con.close()
        candidates.sort(key=lambda c: -c["confidence"])
        for c in candidates:
            c["suggested"] = False
        if candidates and candidates[0]["level"] in ("high", "medium"):
            candidates[0]["suggested"] = True

        return {
            "left": {"database": left_db, "table": left_table, "ref": lref, "columns": lcols},
            "right": {"database": right_db, "table": right_table, "ref": rref, "columns": rcols},
            "candidates": candidates,
            "note": ("These relationships are proposals based on column names and the data actually stored. "
                     "Confirm the pair(s) that are logically related before generating the JOIN."),
        }

    def _measure(self, con, lref, rref, lc, rc, name_score, name_reason, is_fk):
        lq, rq = _qi(lc["name"]), _qi(rc["name"])
        sql = f"""
            WITH l AS (SELECT DISTINCT {lq} AS v FROM {lref} WHERE {lq} IS NOT NULL),
                 r AS (SELECT DISTINCT {rq} AS v FROM {rref} WHERE {rq} IS NOT NULL)
            SELECT (SELECT COUNT(*) FROM l), (SELECT COUNT(*) FROM r),
                   (SELECT COUNT(*) FROM l JOIN r ON l.v = r.v),
                   (SELECT COUNT({lq}) FROM {lref}), (SELECT COUNT({rq}) FROM {rref}),
                   (SELECT COUNT(*) FROM {lref} a JOIN {rref} b ON a.{lq} = b.{rq})"""
        dl, dr, inter, nl, nr, matches = con.execute(sql).fetchone()
        overlap = (inter / min(dl, dr)) if min(dl, dr) else 0.0
        uniq_l, uniq_r = dl > 0 and dl == nl, dr > 0 and dr == nr
        if uniq_l and uniq_r:
            card = "one-to-one"
        elif uniq_l:
            card = "one-to-many"
        elif uniq_r:
            card = "many-to-one"
        else:
            card = "many-to-many"
        categorical = 0 < min(dl, dr) <= 6 and not (uniq_l or uniq_r)

        score = 0.3 * name_score + 0.5 * overlap + 0.2 * (1.0 if (uniq_l or uniq_r) else 0.25)
        reasons, warnings = [name_reason] if name_reason else [], []
        if is_fk:
            score, reasons = max(score, 0.9), ["Declared FOREIGN KEY in the database"] + reasons
        if inter:
            reasons.append(f"{inter} of {min(dl, dr)} distinct values occur on both sides ({round(overlap * 100)}%)")
        if uniq_l or uniq_r:
            side = "both tables" if (uniq_l and uniq_r) else (lref if uniq_l else rref)
            reasons.append(f"Values are unique in {side} (key-like column)")
        if categorical and not is_fk:
            score *= 0.4
            warnings.append(f"Only {min(dl, dr)} distinct value(s) - this looks like a category (e.g. status/provider), "
                            "not a key. Joining on it multiplies rows.")
        if inter == 0:
            score *= 0.2
            warnings.append("No shared values - an INNER JOIN on this pair would return no rows.")
        elif overlap < 0.5:
            warnings.append("Less than half of the values match - the columns may be only partly related.")
        score = round(min(score, 1.0), 2)
        level = "high" if score >= 0.7 else "medium" if score >= 0.4 else "low"
        return {"left_column": lc["name"], "right_column": rc["name"], "left_type": lc["type"], "right_type": rc["type"],
                "confidence": score, "level": level, "cardinality": card, "declared_fk": is_fk,
                "left_distinct": dl, "right_distinct": dr, "matching_values": inter,
                "overlap_pct": round(overlap * 100, 1), "join_rows": matches,
                "reasons": reasons, "warnings": warnings}
