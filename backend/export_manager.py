"""CSV export of the last successful query result.

Every successful execution writes its actual result set to ``exports/<id>.csv``
(using the Python ``csv`` module) and the API returns that id. The download
endpoint streams the stored file, so the CSV always matches what the user saw.
"""
import csv
import os
import re
import uuid
from datetime import datetime

from backend.errors import AppError

_ID = re.compile(r"^[0-9a-f]{32}$")


class ExportManager:
    def __init__(self, export_dir, keep=50):
        self.dir = export_dir
        self.keep = keep
        os.makedirs(self.dir, exist_ok=True)

    def save(self, columns, rows):
        export_id = uuid.uuid4().hex
        path = os.path.join(self.dir, f"{export_id}.csv")
        try:
            # utf-8-sig so Excel opens non-ASCII text correctly
            with open(path, "w", newline="", encoding="utf-8-sig") as fh:
                w = csv.writer(fh)
                w.writerow(columns)
                for r in rows:
                    w.writerow(["" if v is None else v for v in r])
        except OSError as exc:
            raise AppError("export_failed", "The result could not be prepared for CSV export.", 500) from exc
        self._prune()
        return export_id

    def _prune(self):
        files = [os.path.join(self.dir, f) for f in os.listdir(self.dir) if f.endswith(".csv")]
        files.sort(key=os.path.getmtime, reverse=True)
        for old in files[self.keep:]:
            try:
                os.remove(old)
            except OSError:
                pass

    def resolve(self, export_id=None):
        if export_id:
            if not _ID.match(export_id):
                raise AppError("invalid_export", "Invalid export reference.", 400)
            path = os.path.join(self.dir, f"{export_id}.csv")
        else:  # no id supplied: fall back to the most recent result on this server
            files = [os.path.join(self.dir, f) for f in os.listdir(self.dir) if f.endswith(".csv")]
            if not files:
                raise AppError("no_export", "There is no successful query result to export yet. Run a query first.", 404)
            path = max(files, key=os.path.getmtime)
        if not os.path.isfile(path):
            raise AppError("export_expired", "That result is no longer available. Run the query again and re-export.", 404)
        return path

    @staticmethod
    def download_name():
        return f"query_result_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
