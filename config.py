"""Application configuration.

All deployment-specific values come from environment variables so that no
credentials or machine-specific paths live in source code.

Environment variables
---------------------
APP_ENV                 development | production            (default: development)
SECRET_KEY              Flask session signing key            (random per-process if unset)
DATA_DIR                Folder that holds aws.db/azure.db/history.db
                        (default: ./database; point at a persistent disk on Render)
EXPORT_DIR              Folder for generated CSV files       (default: ./exports)
QUERY_TIMEOUT_SECONDS   Hard limit for one query             (default: 10)
MAX_RESULT_ROWS         Rows returned / exported per query   (default: 10000)
HISTORY_MAX_ROWS        History rows kept                    (default: 1000)
RATE_LIMIT_PER_MINUTE   Per-IP limit on query endpoints      (default: 120, 0 = off)
DUCKDB_FORCE_SNAPSHOT   "1" skips the DuckDB SQLite extension and uses the
                        in-memory snapshot fallback          (default: 0)
"""
import os
import secrets

BASE_DIR = os.path.abspath(os.path.dirname(__file__))


def _int(name, default):
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


class Config:
    APP_NAME = "Unified SQL Interface for Multi-Cloud Infrastructure Management and Querying"
    APP_SHORT_NAME = "MultiCloud SQL Manager"
    VERSION = "1.0.0"

    APP_ENV = os.environ.get("APP_ENV", "development").lower()
    DEBUG = False
    SECRET_KEY = os.environ.get("SECRET_KEY") or secrets.token_hex(32)

    BASE_DIR = BASE_DIR
    DATA_DIR = os.path.abspath(os.environ.get("DATA_DIR") or os.path.join(BASE_DIR, "database"))
    EXPORT_DIR = os.path.abspath(os.environ.get("EXPORT_DIR") or os.path.join(BASE_DIR, "exports"))
    DUCKDB_EXTENSION_DIR = os.path.abspath(
        os.environ.get("DUCKDB_EXTENSION_DIR") or os.path.join(BASE_DIR, ".duckdb_extensions")
    )

    AWS_DB_PATH = os.path.join(DATA_DIR, "aws.db")
    AZURE_DB_PATH = os.path.join(DATA_DIR, "azure.db")
    HISTORY_DB_PATH = os.path.join(DATA_DIR, "history.db")

    QUERY_TIMEOUT_SECONDS = _int("QUERY_TIMEOUT_SECONDS", 10)
    MAX_RESULT_ROWS = _int("MAX_RESULT_ROWS", 10000)
    MAX_SQL_LENGTH = 20000
    HISTORY_MAX_ROWS = _int("HISTORY_MAX_ROWS", 1000)
    EXPORT_KEEP_FILES = 50
    RATE_LIMIT_PER_MINUTE = _int("RATE_LIMIT_PER_MINUTE", 120)
    DUCKDB_MEMORY_LIMIT = os.environ.get("DUCKDB_MEMORY_LIMIT", "256MB")
    DUCKDB_THREADS = _int("DUCKDB_THREADS", 2)
    DUCKDB_FORCE_SNAPSHOT = os.environ.get("DUCKDB_FORCE_SNAPSHOT", "0") == "1"

    BENCHMARK_MAX_RUNS = 25
    BENCHMARK_MAX_QUERIES = 3


class DevelopmentConfig(Config):
    DEBUG = True


class ProductionConfig(Config):
    DEBUG = False
    SESSION_COOKIE_SECURE = False  # Render terminates TLS at its proxy
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"


def get_config():
    return ProductionConfig if os.environ.get("APP_ENV", "development").lower() == "production" else DevelopmentConfig
