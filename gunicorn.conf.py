"""Gunicorn configuration (used on Render and any Linux server).

    gunicorn app:app -c gunicorn.conf.py
"""
import os

bind = f"0.0.0.0:{os.environ.get('PORT', '8000')}"
# DuckDB connections are created per request, so threads are safe. Few workers keeps memory low.
workers = int(os.environ.get("WEB_CONCURRENCY", 2))
threads = int(os.environ.get("GUNICORN_THREADS", 4))
worker_class = "gthread"
timeout = 60
graceful_timeout = 20
preload_app = True          # create/seed the databases once, before workers fork
accesslog = "-"
errorlog = "-"
loglevel = os.environ.get("LOG_LEVEL", "info")
