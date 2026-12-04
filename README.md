# Unified SQL Interface for Multi-Cloud Infrastructure Management and Querying

One web-based SQL editor over **two independent SQLite databases** that simulate AWS and Microsoft Azure
infrastructure. DuckDB executes the queries (including cross-database JOINs), SQLGlot parses and validates them,
and a Flask dashboard ties it together. Everything is real: results come from actually executing SQL against
`aws.db` and `azure.db`.

> The two providers are **simulated** local data sources. No live AWS or Azure account is connected, and the UI says so.

[![Tests](../../actions/workflows/tests.yml/badge.svg)](../../actions/workflows/tests.yml)

**Live demo:** _add your Render URL here after deploying (for example `https://multicloud-sql-manager.onrender.com`)_

## Project team

| Name | Roll no. |
|---|---|
| Akul Sharma | 2024a1r066 |
| Aryan Bargotra | 2024a1r079 |

5th semester - Major Project. Faculty: Ruqia Aslam / Rahul Jha.

## Quick start

```bash
cd unified-sql-multicloud
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python app.py                                          # http://127.0.0.1:5000
```

On first start the app creates `database/aws.db`, `azure.db` and `history.db` and seeds sample data. Existing
databases are **never overwritten**. To rebuild the sample data on purpose: `python database/initialize.py --reset`.

Run the tests: `pip install pytest && python -m pytest tests -v`

## Project structure

```
unified-sql-multicloud/
├── app.py                  Flask app + all API routes
├── config.py               Settings from environment variables
├── requirements.txt  gunicorn.conf.py  render.yaml  Procfile  .env.example
├── database/
│   ├── initialize.py       Creates + seeds aws.db / azure.db / history.db (only if missing)
│   └── aws.db  azure.db  history.db      (created on first run)
├── backend/
│   ├── database_manager.py       SQLite access; builds a locked-down DuckDB connection per query
│   ├── unified_schema.py         Logical tables + column/value mapping (CREATE VIEW generator)
│   ├── query_validator.py        SQLGlot validation: read-only, one statement, known tables, analysis
│   ├── query_engine.py           Executes queries, timeout, row cap, friendly error translation
│   ├── relationship_detector.py  Finds join candidates using names AND actual value overlap
│   ├── auto_join.py              Generates JOIN SQL from confirmed column pairs
│   ├── resource_manager.py       Dashboard statistics + Resource Explorer queries
│   ├── query_history.py          Persistent history (history.db)
│   ├── benchmark.py              Repeated-run timing (pandas statistics)
│   ├── export_manager.py         CSV export (csv module)
│   ├── sample_queries.py         29 sample queries, all executed by the tests
│   └── errors.py
├── templates/   index.html (shell) + one partial per page
├── static/      css/style.css, js/ (app, dashboard, query_editor, resources, providers, auto_join, history, benchmark, settings), vendor/ (Bootstrap, Chart.js, CodeMirror, fonts - bundled, no CDN needed)
├── exports/     CSV files of recent results (last 50 kept)
└── tests/       test_verification.py
```

## Database schema

**aws.db** - `cloud_accounts`, `vpc_networks`, `ec2_instances`, `s3_buckets`
**azure.db** - `cloud_accounts`, `virtual_networks`, `virtual_machines`, `blob_storage`

Each has primary keys, foreign keys (resources -> `cloud_accounts`, VMs -> networks), CHECK constraints and indexes on
account, region and status. The providers deliberately use different column names (`instance_id` / `vm_id`,
`region` / `location`, `status` / `power_state`) so the unified layer has real work to do.
Accounts use an organisation key `ACC-xxxx` shared by both clouds (a business unit can run on AWS, Azure or both);
that is what makes cross-database joins meaningful. Four accounts exist in both clouds, two only in AWS, two only in Azure.

### Unified logical tables (defined in `backend/unified_schema.py`)

| Unified table | Built from |
|---|---|
| `resources` | ec2_instances, s3_buckets, vpc_networks + virtual_machines, blob_storage, virtual_networks |
| `compute_instances` | ec2_instances + virtual_machines (instance type, OS, network) |
| `storage` | s3_buckets + blob_storage |
| `networks` | vpc_networks + virtual_networks |
| `cloud_accounts` | both `cloud_accounts` tables |

The mapping normalises column names, statuses (Azure `Deallocated`/`Stopped` -> `stopped`), storage tiers, regions
(`us-east-1` / `eastus` -> geography `US East`) and dates, while preserving `provider`, native `region`,
`source_status`, `source_database` and `source_table` in every row.
Native tables are always reachable as `aws.<table>` and `azure.<table>`; with "AWS Only" / "Azure Only" selected they also
work without a prefix.

## How queries are executed and kept safe

1. SQLGlot parses the SQL (DuckDB, SQLite, PostgreSQL or MySQL dialect; non-DuckDB is translated).
2. Only a single SELECT / WITH / UNION is accepted. DROP, DELETE, UPDATE, INSERT, ALTER, CREATE, ATTACH, DETACH,
   PRAGMA, COPY, SET and multiple statements are rejected, including when nested. Keywords inside string literals are fine.
3. Every table must exist; file/system functions and table functions (`read_csv`, `glob`, `duckdb_settings` ...) are blocked.
4. DuckDB re-checks that the statement is a SELECT, the SQLite files are attached **read-only**, and DuckDB file access is disabled.
5. Limits: 10 s timeout (query is interrupted), 256 MB memory, 10,000 rows, 20,000 characters, per-IP rate limit.
6. Errors are translated to plain messages with hints (for example `Column 'cpu' does not exist. Did you mean: cpu_usage, cpu_cores?`). Tracebacks only go to the server log.

**DuckDB attach modes.** Normally DuckDB's `sqlite` extension attaches both files read-only ("extension" mode). If the
extension cannot be downloaded (no internet on first start), the app automatically falls back to "snapshot" mode: the same
tables are copied into in-memory DuckDB schemas `aws` and `azure` for the duration of each query. SQL is identical in both
modes; the active mode is shown in Settings and `/api/health`.

## Features

Overview dashboard (8 live statistics, 4 Chart.js charts with table views) - SQL editor (syntax highlighting, execute,
validate, format, clear, sample library, schema browser, provider selector, timing, row count, CSV export) - Resource Explorer
(search, provider/type/status filters, sorting, pagination) - Cloud Providers (status cards + working connection test) -
Auto JOIN Builder (relationship detection with confidence, reasons and warnings; INNER/LEFT/RIGHT/FULL; open in editor or
preview) - Query History (persistent, search, re-run, delete, clear with confirmation) - Query Benchmark (repeat/compare, min/avg/median/max/std-dev,
labelled as local prototype measurements) - Settings.

## API

`GET /api/health` - `GET /api/dashboard/stats` - `GET /api/resources` - `GET /api/providers` - `POST /api/providers/<aws|azure>/test` -
`GET /api/schema` - `POST /api/query/execute` - `POST /api/query/validate` - `POST /api/query/format` - `GET /api/query/samples` -
`GET /api/query/history` - `POST /api/query/history/reexecute` - `DELETE /api/query/history[/<id>]` - `GET /api/query/export?id=` -
`GET /api/join/catalog` - `POST /api/join/detect` - `POST /api/join/generate` - `GET /api/benchmark/presets` - `POST /api/benchmark/run` - `GET /api/settings`

All return JSON: `{"success": true, ...}` or `{"success": false, "error": {"code", "message", "hint"}}` with 400 (invalid), 403 (unsafe),
404, 408 (timeout), 422 (unsupported SQL), 429 (rate limit), 503 (database unavailable).

## Public deployment (GitHub + Render)

1. **GitHub**: `git init && git add . && git commit -m "Initial commit"`, create an empty repo on github.com, then
   `git remote add origin <url> && git push -u origin main`. (`.gitignore` already excludes `.env`, `*.db`, exports.)
2. **Render**: New + > **Blueprint** > select the repository. `render.yaml` must be at the **top level** of the repo (not inside a
   sub-folder) and sets the build (`bash build.sh`: installs packages, creates the databases, tries to pre-install the DuckDB
   SQLite extension), the start command (`gunicorn app:app -c gunicorn.conf.py`), the health check (`/api/health`) and environment
   variables (`APP_ENV=production`, generated `SECRET_KEY`). No credentials live in the code.
   Alternatively create a Web Service manually with Build Command `bash build.sh` and the same start command.
3. Open the `onrender.com` URL Render gives you.

**Render troubleshooting**

| Message | Cause and fix |
|---|---|
| `Blueprint file render.yaml not found on main branch` | The files are inside a wrapping folder, or `render.yaml` was not uploaded. Upload the files *inside* the project folder so `app.py`, `render.yaml` and `build.sh` show on the repo's first page. |
| `mapping values are not allowed in this context` | A YAML syntax error in `render.yaml`. Use the `render.yaml` in this repo as is. |
| Build fails at `pip install` | Check `.python-version` / `PYTHON_VERSION` is `3.12.x` and `requirements.txt` was uploaded. |

**Persistence - important.** Render's **free** plan has an ephemeral filesystem: the sample databases are re-created automatically on every
deploy/restart (so the app always works), but **query history is lost** on restart, and the free service sleeps after ~15 minutes idle (first
request takes ~30 s to wake). For permanent history, use a paid instance with a disk: change `plan: free` to `starter`, uncomment the
`disk:` block in `render.yaml` and set `DATA_DIR=/var/data`. The databases are then created once on the disk and never overwritten.
All visitors share one history; use a private deployment if that matters.

Environment variables: see `config.py` / `.env.example` (`DATA_DIR`, `QUERY_TIMEOUT_SECONDS`, `MAX_RESULT_ROWS`, `RATE_LIMIT_PER_MINUTE`, `DUCKDB_FORCE_SNAPSHOT` ...).

## Sample queries

The editor's "Load sample query" menu contains A-J from the project brief plus 19 more (DISTINCT, IN, BETWEEN, LIKE, IS NULL, all five aggregates,
HAVING, INNER/LEFT/RIGHT/FULL/CROSS joins, multiple joins, subquery, UNION, CTE, CASE, provider-only queries). Each is run by the test-suite.

## Limitations (prototype)

Read-only by design. Cross-database JOINs run in DuckDB over snapshots/attachments, not as distributed transactions. Timings are local and not
representative of real clouds. Data is synthetic.


## Third-party components

The browser libraries in `static/vendor/` (Bootstrap 5, Chart.js, CodeMirror 5, Bootstrap Icons, Inter, JetBrains Mono)
are included unmodified so the app runs offline and under a strict Content Security Policy. Each remains under its own
licence. Python dependencies are listed in `requirements.txt`.

## Notes for the repository

* `database/*.db`, `exports/*.csv`, `.env` and virtual environments are git-ignored. The three SQLite files are created
  automatically on first start (`python database/initialize.py`).
* No secrets are stored in this repository. Copy `.env.example` to `.env` for local settings.
