"""Automated verification of the 15 checks from the project brief.

Run:  python -m pytest tests -v
Every expected value is computed independently with Python's sqlite3 module on
the raw .db files - never from the application's own code - so a pass means the
web app really returns what is in the databases.
"""
import csv
import io
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.request
import json

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
TMP = tempfile.mkdtemp(prefix="mcsql_test_")
os.environ.update(DATA_DIR=os.path.join(TMP, "data"), EXPORT_DIR=os.path.join(TMP, "exports"),
                  RATE_LIMIT_PER_MINUTE="0", APP_ENV="development")

from app import app  # noqa: E402  (must import after env is set)
from config import Config  # noqa: E402

AWS, AZ = os.path.join(TMP, "data", "aws.db"), os.path.join(TMP, "data", "azure.db")


@pytest.fixture(scope="module")
def client():
    return app.test_client()


def sq(path, sql, params=()):
    c = sqlite3.connect(path)
    try:
        return c.execute(sql, params).fetchall()
    finally:
        c.close()


def run(client, sql, provider="all", **extra):
    r = client.post("/api/query/execute", json={"sql": sql, "provider": provider, **extra})
    return r.status_code, r.get_json()


# ---- 1-3 databases ---------------------------------------------------------
import hashlib
_HASH = {}


def _sha(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def test_01_both_databases_created_with_required_tables():
    _HASH.update(aws=_sha(AWS), azure=_sha(AZ))
    aws = {r[0] for r in sq(AWS, "SELECT name FROM sqlite_master WHERE type='table'")}
    az = {r[0] for r in sq(AZ, "SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"ec2_instances", "s3_buckets", "vpc_networks", "cloud_accounts"} <= aws
    assert {"virtual_machines", "blob_storage", "virtual_networks", "cloud_accounts"} <= az
    assert os.path.isfile(os.path.join(TMP, "data", "history.db"))


def test_02_sample_data_inserted_and_foreign_keys_valid():
    for path, tables in ((AWS, ["ec2_instances", "s3_buckets", "vpc_networks", "cloud_accounts"]),
                         (AZ, ["virtual_machines", "blob_storage", "virtual_networks", "cloud_accounts"])):
        for t in tables:
            assert sq(path, f"SELECT COUNT(*) FROM {t}")[0][0] > 0, t
        assert sq(path, "PRAGMA foreign_key_check") == []
        assert sq(path, "PRAGMA index_list(cloud_accounts)") is not None


def test_03_databases_accessible_independently(client):
    code, d = run(client, "SELECT COUNT(*) AS n FROM resources", "aws")
    assert d["rows"][0][0] == sum(sq(AWS, f"SELECT COUNT(*) FROM {t}")[0][0] for t in ("ec2_instances", "s3_buckets", "vpc_networks"))
    code, d = run(client, "SELECT COUNT(*) AS n FROM resources", "azure")
    assert d["rows"][0][0] == sum(sq(AZ, f"SELECT COUNT(*) FROM {t}")[0][0] for t in ("virtual_machines", "blob_storage", "virtual_networks"))
    code, d = run(client, "SELECT * FROM azure.cloud_accounts", "aws")   # azure is not visible in AWS-only mode
    assert code == 400 and d["error"]["code"] == "provider_unavailable"


# ---- 4-5 unified + provider queries ---------------------------------------
def test_04_unified_select_returns_rows_from_both_databases(client):
    code, d = run(client, "SELECT * FROM resources")
    expected = sum(sq(AWS, f"SELECT COUNT(*) FROM {t}")[0][0] for t in ("ec2_instances", "s3_buckets", "vpc_networks")) + \
        sum(sq(AZ, f"SELECT COUNT(*) FROM {t}")[0][0] for t in ("virtual_machines", "blob_storage", "virtual_networks"))
    assert code == 200 and d["row_count"] == expected
    col = d["columns"].index("provider")
    assert {r[col] for r in d["rows"]} == {"AWS", "Azure"}
    assert {"source_database", "source_table"} <= set(d["columns"])   # provenance preserved


def test_05_provider_specific_queries(client):
    _, d = run(client, "SELECT * FROM resources WHERE provider = 'AWS'")
    assert d["row_count"] == 70 and all(r[d["columns"].index("source_database")] == "aws.db" for r in d["rows"])
    _, d = run(client, "SELECT instance_id FROM ec2_instances WHERE status = 'running'", "aws")
    assert d["row_count"] == sq(AWS, "SELECT COUNT(*) FROM ec2_instances WHERE status='running'")[0][0]
    _, d = run(client, "SELECT vm_id FROM virtual_machines WHERE power_state = 'Running'", "azure")
    assert d["row_count"] == sq(AZ, "SELECT COUNT(*) FROM virtual_machines WHERE power_state='Running'")[0][0]
    _, d = run(client, "SELECT * FROM resources WHERE status='stopped' AND resource_type='Virtual Machine'")
    exp = sq(AWS, "SELECT COUNT(*) FROM ec2_instances WHERE status='stopped'")[0][0] + \
        sq(AZ, "SELECT COUNT(*) FROM virtual_machines WHERE power_state IN ('Stopped','Deallocated')")[0][0]
    assert d["row_count"] == exp          # Azure Deallocated/Stopped normalised to 'stopped'


# ---- 6 cross-database JOIN --------------------------------------------------
def test_06_cross_database_join_matches_python_join(client):
    sql = ("SELECT a.instance_id, a.account_id, b.account_name FROM aws.ec2_instances a "
           "JOIN azure.cloud_accounts b ON a.account_id = b.account_id")
    code, d = run(client, sql)
    az = {r[0]: r[1] for r in sq(AZ, "SELECT account_id, account_name FROM cloud_accounts")}
    expected = {(i, a, az[a]) for i, a in sq(AWS, "SELECT instance_id, account_id FROM ec2_instances") if a in az}
    assert code == 200 and {tuple(r) for r in d["rows"]} == expected and expected
    assert d["query_type"] == "Cross-Database JOIN"


@pytest.mark.parametrize("kind", ["LEFT", "RIGHT", "FULL OUTER", "INNER", "CROSS"])
def test_06b_all_join_types_cross_database(client, kind):
    on = "" if kind == "CROSS" else "ON a.account_id = b.account_id"
    code, d = run(client, f"SELECT a.account_id, b.account_id FROM aws.cloud_accounts a {kind} JOIN azure.cloud_accounts b {on}")
    aws = [r[0] for r in sq(AWS, "SELECT account_id FROM cloud_accounts")]
    az = [r[0] for r in sq(AZ, "SELECT account_id FROM cloud_accounts")]
    inner = len(set(aws) & set(az))
    exp = {"INNER": inner, "LEFT": len(aws), "RIGHT": len(az), "FULL OUTER": len(aws) + len(az) - inner, "CROSS": len(aws) * len(az)}[kind]
    assert code == 200 and d["row_count"] == exp


# ---- 7 SQL features ----------------------------------------------------------
def test_07_where_group_order_aggregates(client):
    _, d = run(client, "SELECT COUNT(*), SUM(memory_gb), AVG(cpu_usage), MIN(cpu_usage), MAX(cpu_usage) FROM compute_instances WHERE provider = 'AWS'")
    cnt, mem, avg, mn, mx = d["rows"][0]
    raw = sq(AWS, "SELECT COUNT(*), SUM(memory_gb), AVG(cpu_usage), MIN(cpu_usage), MAX(cpu_usage) FROM ec2_instances")[0]
    assert (cnt, mem, mn, mx) == (raw[0], raw[1], raw[3], raw[4]) and abs(avg - raw[2]) < 1e-9
    _, d = run(client, "SELECT region, COUNT(*) c FROM resources GROUP BY region HAVING COUNT(*) > 5 ORDER BY c DESC, region")
    assert d["row_count"] > 0 and [r[1] for r in d["rows"]] == sorted([r[1] for r in d["rows"]], reverse=True)
    _, d = run(client, "SELECT DISTINCT provider FROM resources ORDER BY provider")
    assert d["rows"] == [["AWS"], ["Azure"]]
    _, d = run(client, "SELECT resource_name FROM resources WHERE region IN ('us-east-1') AND cpu_usage BETWEEN 10 AND 90 AND resource_name LIKE '%prod%' ORDER BY resource_name LIMIT 5")
    assert d["row_count"] <= 5
    _, d = run(client, "SELECT COUNT(*) FROM resources WHERE cpu_usage IS NULL AND resource_type = 'Virtual Machine'")
    exp = sq(AWS, "SELECT COUNT(*) FROM ec2_instances WHERE cpu_usage IS NULL")[0][0] + sq(AZ, "SELECT COUNT(*) FROM virtual_machines WHERE cpu_utilization IS NULL")[0][0]
    assert d["rows"][0][0] == exp


def test_07b_advanced_sql(client):
    for sql in ["WITH t AS (SELECT provider, COUNT(*) n FROM resources GROUP BY provider) SELECT * FROM t",
                "SELECT * FROM resources WHERE cpu_usage > (SELECT AVG(cpu_usage) FROM resources)",
                "SELECT provider FROM resources UNION SELECT provider FROM cloud_accounts",
                "SELECT CASE WHEN cpu_usage > 70 THEN 'hi' ELSE 'ok' END l, COUNT(*) FROM compute_instances GROUP BY 1",
                "SELECT a.resource_id FROM resources a JOIN cloud_accounts c ON a.account_id=c.account_id JOIN networks n ON n.account_id=a.account_id LIMIT 3"]:
        code, d = run(client, sql)
        assert code == 200, (sql, d)


def test_07c_dialect_translation(client):
    code, d = run(client, "SELECT IFNULL(cpu_usage, 0) AS c FROM resources LIMIT 2", dialect="sqlite")
    assert code == 200 and d["transpiled"] is True


def test_07d_timeout_protection(client, monkeypatch):
    monkeypatch.setattr(Config, "QUERY_TIMEOUT_SECONDS", 1)
    t0 = time.time()
    code, d = run(client, "SELECT COUNT(*) FROM resources a, resources b, resources c, resources d, resources e, resources f "
                          "WHERE a.cpu_usage+b.cpu_usage+c.cpu_usage+d.cpu_usage+e.cpu_usage+f.cpu_usage > 99999")
    assert code == 408 and d["error"]["code"] == "query_timeout" and time.time() - t0 < 6


# ---- 8 invalid queries -------------------------------------------------------
@pytest.mark.parametrize("sql,code_", [
    ("", "empty_query"), ("   ", "empty_query"), ("SELECT * FROM no_such_table", "invalid_table"),
    ("SELECT no_such_col FROM resources", "invalid_column"), ("SELEC * FROM resources", "syntax_error"),
    ("SELECT * FROM resources WHERE", "syntax_error"), ("SELECT foo_bar(1)", "unknown_function"),
    ("SELECT account_id FROM resources a JOIN cloud_accounts b ON a.account_id=b.account_id", "ambiguous_column"),
])
def test_08_invalid_queries_give_friendly_errors(client, sql, code_):
    status, d = run(client, sql)
    assert status in (400, 422) and d["success"] is False and d["error"]["code"] == code_
    text = json.dumps(d)
    assert "Traceback" not in text and "File \"" not in text


# ---- 9 unsafe ----------------------------------------------------------------
@pytest.mark.parametrize("sql", [
    "DROP TABLE resources", "DROP TABLE aws.ec2_instances", "DELETE FROM aws.ec2_instances", "UPDATE aws.ec2_instances SET status='x'",
    "INSERT INTO aws.cloud_accounts VALUES (1)", "ALTER TABLE aws.ec2_instances ADD COLUMN x INT", "CREATE TABLE t (a INT)",
    "CREATE VIEW v AS SELECT 1", "ATTACH 'evil.db' AS e", "DETACH aws", "PRAGMA table_info('x')", "COPY (SELECT 1) TO '/tmp/x.csv'",
    "SELECT 1; SELECT 2", "SELECT 1; DROP TABLE resources", "SELECT * FROM read_csv('/etc/passwd')", "SELECT * FROM '/etc/passwd'",
    "SELECT * FROM glob('/*')", "SELECT current_setting('threads')", "INSTALL httpfs", "SET enable_external_access=true", "EXPLAIN SELECT 1",
])
def test_09_unsafe_queries_rejected(client, sql):
    status, d = run(client, sql)
    assert status in (400, 403, 422) and d["success"] is False, sql


def test_09b_data_unchanged_after_attacks():
    # byte-for-byte identical to the freshly created files, after every query and attack above
    assert (_sha(AWS), _sha(AZ)) == (_HASH["aws"], _HASH["azure"])
    assert sq(AWS, "SELECT COUNT(*) FROM ec2_instances")[0][0] == 46
    assert sq(AZ, "SELECT COUNT(*) FROM virtual_machines")[0][0] == 40


def test_09c_keywords_inside_strings_are_fine(client):
    code, d = run(client, "SELECT resource_name FROM resources WHERE resource_name LIKE '%drop%delete%' ")
    assert code == 200


# ---- 10 CSV export -----------------------------------------------------------
def test_10_csv_export_matches_result(client):
    _, d = run(client, "SELECT provider, COUNT(*) AS total FROM resources GROUP BY provider ORDER BY provider")
    r = client.get("/api/query/export?id=" + d["export_id"])
    assert r.status_code == 200 and "text/csv" in r.mimetype and "attachment" in r.headers["Content-Disposition"]
    rows = list(csv.reader(io.StringIO(r.data.decode("utf-8-sig"))))
    assert rows[0] == ["provider", "total"] and rows[1:] == [[str(a), str(b)] for a, b in d["rows"]]


def test_10b_csv_export_empty_result_and_errors(client):
    _, d = run(client, "SELECT * FROM resources WHERE provider = 'Nope'")
    assert d["row_count"] == 0
    rows = list(csv.reader(io.StringIO(client.get("/api/query/export?id=" + d["export_id"]).data.decode("utf-8-sig"))))
    assert len(rows) == 1 and "resource_id" in rows[0]
    assert client.get("/api/query/export?id=../../etc/passwd").status_code == 400
    assert client.get("/api/query/export?id=" + "0" * 32).status_code == 404


# ---- 11 history ---------------------------------------------------------------
def test_11_history_saved_rerun_search_clear(client):
    client.delete("/api/query/history", json={"confirm": True})
    run(client, "SELECT 1 AS good_one")
    run(client, "SELECT * FROM missing_tbl")
    run(client, "DROP TABLE x")
    h = client.get("/api/query/history").get_json()
    assert h["total"] == 3 and h["summary"]["success"] == 1 and h["summary"]["failed"] == 2
    ok = next(i for i in h["items"] if i["status"] == "success")
    assert ok["row_count"] == 1 and ok["duration_ms"] is not None and ok["executed_at"].endswith("Z")
    assert client.get("/api/query/history?q=good_one").get_json()["total"] == 1
    assert client.get("/api/query/history?status=failed").get_json()["total"] == 2
    re = client.post("/api/query/history/reexecute", json={"id": ok["id"]}).get_json()
    assert re["success"] and re["rows"] == [[1]]
    assert client.get("/api/query/history").get_json()["total"] == 4
    assert client.delete("/api/query/history").status_code == 400       # confirmation required
    assert client.delete("/api/query/history", json={"confirm": True}).get_json()["deleted"] == 4
    assert client.get("/api/query/history").get_json()["total"] == 0
    # history lives in its own SQLite file
    assert os.path.getsize(os.path.join(TMP, "data", "history.db")) > 0


# ---- 12 dashboard -------------------------------------------------------------
def test_12_dashboard_matches_database(client):
    t = client.get("/api/dashboard/stats").get_json()["totals"]
    a = sum(sq(AWS, f"SELECT COUNT(*) FROM {x}")[0][0] for x in ("ec2_instances", "s3_buckets", "vpc_networks"))
    z = sum(sq(AZ, f"SELECT COUNT(*) FROM {x}")[0][0] for x in ("virtual_machines", "blob_storage", "virtual_networks"))
    assert (t["aws_total"], t["azure_total"], t["total"]) == (a, z, a + z)
    assert t["running"] == sq(AWS, "SELECT COUNT(*) FROM ec2_instances WHERE status='running'")[0][0] + sq(AZ, "SELECT COUNT(*) FROM virtual_machines WHERE power_state='Running'")[0][0]
    assert t["stopped"] == sq(AWS, "SELECT COUNT(*) FROM ec2_instances WHERE status='stopped'")[0][0] + sq(AZ, "SELECT COUNT(*) FROM virtual_machines WHERE power_state IN ('Stopped','Deallocated')")[0][0]
    assert t["storage_resources"] == sq(AWS, "SELECT COUNT(*) FROM s3_buckets")[0][0] + sq(AZ, "SELECT COUNT(*) FROM blob_storage")[0][0]
    assert t["network_resources"] == sq(AWS, "SELECT COUNT(*) FROM vpc_networks")[0][0] + sq(AZ, "SELECT COUNT(*) FROM virtual_networks")[0][0]
    charts = client.get("/api/dashboard/stats").get_json()["charts"]
    assert sum(r["total"] for r in charts["by_provider"]) == a + z
    assert sum(r["total"] for r in charts["by_region"]) == a + z


def test_12b_resource_explorer_filters_sort_pagination(client):
    d = client.get("/api/resources?provider=Azure&resource_type=Virtual%20Machine&status=running&per_page=10").get_json()
    assert d["total"] == sq(AZ, "SELECT COUNT(*) FROM virtual_machines WHERE power_state='Running'")[0][0]
    assert all(i["provider"] == "Azure" and i["status"] == "running" for i in d["items"])
    p1 = client.get("/api/resources?per_page=20&page=1&sort=resource_name").get_json()
    p2 = client.get("/api/resources?per_page=20&page=2&sort=resource_name").get_json()
    assert {i["resource_id"] for i in p1["items"]}.isdisjoint({i["resource_id"] for i in p2["items"]})
    names = [i["resource_name"] for i in p1["items"]]
    assert names == sorted(names)
    desc = client.get("/api/resources?sort=cpu_usage&order=desc&per_page=3").get_json()["items"]
    assert desc[0]["cpu_usage"] >= desc[1]["cpu_usage"]
    s = client.get("/api/resources?q=prod").get_json()
    assert s["total"] > 0 and all("prod" in (i["resource_name"] + i["account_id"] + i["region"] + i["resource_id"] + i["status"]).lower() for i in s["items"])


# ---- 13 Auto JOIN --------------------------------------------------------------
def test_13_auto_join_detects_and_generates_executable_sql(client):
    det = client.post("/api/join/detect", json={"left_database": "aws", "left_table": "ec2_instances",
                                                 "right_database": "azure", "right_table": "cloud_accounts"}).get_json()
    best = det["candidates"][0]
    assert (best["left_column"], best["right_column"]) == ("account_id", "account_id") and best["level"] == "high"
    cats = [c for c in det["candidates"] if c["left_column"] in ("status", "provider")]
    assert all(c["level"] == "low" for c in cats)             # similar names are NOT blindly trusted
    for jt in ("INNER", "LEFT", "RIGHT", "FULL"):
        g = client.post("/api/join/generate", json={"left_database": "aws", "left_table": "ec2_instances", "right_database": "azure",
                        "right_table": "cloud_accounts", "join_type": jt, "pairs": [{"left": "account_id", "right": "account_id"}], "limit": 0}).get_json()
        assert g["success"] and g["validation"]["valid"], g
        code, r = run(client, g["sql"])
        assert code == 200 and r["row_count"] > 0, (jt, r)
    fk = client.post("/api/join/detect", json={"left_database": "aws", "left_table": "ec2_instances",
                                                "right_database": "aws", "right_table": "vpc_networks"}).get_json()
    assert any(c["declared_fk"] and c["left_column"] == "vpc_id" for c in fk["candidates"])
    bad = client.post("/api/join/generate", json={"left_database": "aws", "left_table": "ec2_instances", "right_database": "azure",
                      "right_table": "cloud_accounts", "join_type": "INNER", "pairs": [{"left": "nope", "right": "account_id"}]})
    assert bad.status_code == 400
    assert client.post("/api/join/detect", json={"left_database": "aws", "left_table": "x; DROP", "right_database": "azure", "right_table": "cloud_accounts"}).status_code == 400


def test_13b_unified_tables_join_builder(client):
    det = client.post("/api/join/detect", json={"left_database": "unified", "left_table": "resources", "right_database": "unified", "right_table": "cloud_accounts"}).get_json()
    assert det["candidates"]
    g = client.post("/api/join/generate", json={"left_database": "unified", "left_table": "resources", "right_database": "unified", "right_table": "cloud_accounts",
                    "join_type": "LEFT", "pairs": [{"left": "account_id", "right": "account_id"}, {"left": "provider", "right": "provider"}]}).get_json()
    assert run(client, g["sql"])[0] == 200


# ---- 14 frontend-facing endpoints ---------------------------------------------
def test_14_samples_all_execute(client):
    samples = client.get("/api/query/samples").get_json()["samples"]
    assert len(samples) >= 10 and {s["id"] for s in samples} >= set("ABCDEFGHIJ")
    for s in samples:
        code, d = run(client, s["sql"], s["provider"])
        assert code == 200, (s["id"], d)


def test_14b_providers_schema_health_settings_benchmark(client):
    p = client.get("/api/providers").get_json()
    assert [x["key"] for x in p["providers"]] == ["aws", "azure"] and all(x["simulated"] for x in p["providers"])
    assert client.post("/api/providers/aws/test").get_json()["passed"] is True
    assert client.post("/api/providers/gcp/test").status_code == 404
    assert client.get("/api/schema").get_json()["unified"].keys() >= {"resources", "storage", "networks", "cloud_accounts"}
    assert client.get("/api/health").get_json()["status"] == "ok"
    assert client.get("/api/settings").get_json()["settings"]["query_timeout_seconds"]
    v = client.post("/api/query/validate", json={"sql": "SELECT * FROM resources"}).get_json()["validation"]
    assert v["valid"] and v["tables"] == ["resources"]
    f = client.post("/api/query/format", json={"sql": "select a from resources where b=1"}).get_json()["sql"]
    assert "SELECT" in f and "\n" in f
    for pr in client.get("/api/benchmark/presets").get_json()["presets"]:
        b = client.post("/api/benchmark/run", json={"queries": pr["queries"], "provider": pr["provider"], "runs": 3}).get_json()
        assert all(r["status"] == "success" and len(r["durations_ms"]) == 3 for r in b["results"]) and "not representative" in b["disclaimer"]
    assert client.post("/api/benchmark/run", json={"queries": [{"sql": "SELECT 1"}], "runs": 999}).status_code == 400
    assert client.get("/").status_code == 200
    assert client.get("/api/nope").get_json()["error"]["code"] == "http_404"
    assert client.post("/api/query/execute", data="not json", content_type="application/json").status_code == 400


# ---- 15 restart ----------------------------------------------------------------
def _free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


def _start(port, data_dir):
    env = dict(os.environ, PORT=str(port), DATA_DIR=data_dir, EXPORT_DIR=os.path.join(data_dir, "exp"), HOST="127.0.0.1")
    proc = subprocess.Popen([sys.executable, os.path.join(ROOT, "app.py")], cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(60):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=1); return proc
        except Exception:
            time.sleep(0.5)
    proc.kill(); raise RuntimeError("server did not start")


def _call(port, path, body=None, method=None):
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"}, method=method or ("POST" if body is not None else "GET"))
    try:
        return json.load(urllib.request.urlopen(req, timeout=15))
    except urllib.error.HTTPError as e:
        return json.load(e)


def test_15_application_works_after_restart_and_keeps_data():
    data = os.path.join(TMP, "restart"); port = _free_port()
    proc = _start(port, data)
    try:
        assert _call(port, "/api/query/execute", {"sql": "SELECT COUNT(*) FROM resources"})["rows"] == [[132]]
        _call(port, "/api/query/execute", {"sql": "SELECT 'before restart' AS marker"})
    finally:
        proc.terminate(); proc.wait(10)
    # user-modified data must survive a restart (no re-seeding / overwriting)
    c = sqlite3.connect(os.path.join(data, "aws.db")); c.execute("INSERT INTO cloud_accounts VALUES ('ACC-9999','Extra (AWS)','AWS','999999999999','x@y.z','Development',1.0,'active','2026-01-01')")
    c.commit(); c.close()
    proc = _start(port, data)
    try:
        assert _call(port, "/api/query/execute", {"sql": "SELECT COUNT(*) FROM aws.cloud_accounts"})["rows"] == [[7]]
        hist = _call(port, "/api/query/history")
        assert any("before restart" in i["sql_text"] for i in hist["items"])        # history persisted
        assert _call(port, "/api/health")["status"] == "ok"
    finally:
        proc.terminate(); proc.wait(10)
