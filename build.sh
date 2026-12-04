#!/usr/bin/env bash
# Build step used by render.yaml. Stops on the first real error.
set -e
pip install -r requirements.txt
python database/initialize.py
# Optional: fetch the DuckDB SQLite extension. If it cannot be downloaded the app
# automatically uses its in-memory snapshot mode, so a failure here is not fatal.
python - <<'PY' || echo "DuckDB sqlite extension not installed - using snapshot mode"
import duckdb
c = duckdb.connect(config={"extension_directory": ".duckdb_extensions"})
c.execute("INSTALL sqlite")
PY
