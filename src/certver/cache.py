"""Local SQLite cache of extractions, keyed by file hash, model and prompt version.

Stores the model's observations only, never file contents. Re-running (e.g. dry-run, then
live) doesn't pay for the same file twice.
"""

import sqlite3
from pathlib import Path

from certver.models import Extraction


class ExtractionCache:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        self._db = sqlite3.connect(path)
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS extractions ("
            " key TEXT PRIMARY KEY, json TEXT NOT NULL,"
            " created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)"
        )

    @staticmethod
    def key(sha256: str, model: str, prompt_version: str) -> str:
        return f"{sha256}:{model}:{prompt_version}"

    def get(self, key: str) -> Extraction | None:
        row = self._db.execute("SELECT json FROM extractions WHERE key = ?", (key,)).fetchone()
        return Extraction.model_validate_json(row[0]) if row else None

    def put(self, key: str, extraction: Extraction) -> None:
        with self._db:
            self._db.execute(
                "INSERT OR REPLACE INTO extractions (key, json) VALUES (?, ?)",
                (key, extraction.model_dump_json()),
            )

    def close(self) -> None:
        self._db.close()
