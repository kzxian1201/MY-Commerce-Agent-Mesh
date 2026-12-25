"""File-backed journal. One process owns the file; a second opener is refused, not queued."""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any

from mesh_contracts.errors import MeshError


class SqliteJournal:
    def __init__(self, path: Path) -> None:
        self._lock = threading.Lock()
        self._db = None
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            self._db = sqlite3.connect(path, isolation_level=None, check_same_thread=False, timeout=0)
            for sql in ("PRAGMA locking_mode=EXCLUSIVE", "PRAGMA journal_mode=WAL", "PRAGMA synchronous=FULL",
                        "CREATE TABLE IF NOT EXISTS records (seq INTEGER PRIMARY KEY AUTOINCREMENT, stream TEXT NOT NULL, "
                        "key TEXT, body TEXT NOT NULL, UNIQUE (stream, key))",
                        "BEGIN EXCLUSIVE", "COMMIT"):  # take the file lock now and keep it
                self._db.execute(sql)
        except (sqlite3.Error, OSError) as e:
            self.close()
            raise MeshError("STORE_UNAVAILABLE", type(e).__name__) from None

    def _run(self, sql: str, args: tuple[Any, ...]) -> sqlite3.Cursor:
        if self._db is None:
            raise MeshError("STORE_UNAVAILABLE", "closed")
        try:
            return self._db.execute(sql, args)
        except sqlite3.IntegrityError:
            raise
        except sqlite3.Error as e:
            raise MeshError("STORE_UNAVAILABLE", type(e).__name__) from None

    def append(self, stream: str, record: dict[str, Any], key: str | None = None) -> bool:
        with self._lock:
            try:
                self._run("INSERT INTO records (stream, key, body) VALUES (?, ?, ?)", (stream, key, json.dumps(record)))
            except sqlite3.IntegrityError:
                return False
            return True

    def get(self, stream: str, key: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._run("SELECT body FROM records WHERE stream = ? AND key = ?", (stream, key)).fetchone()
        return None if row is None else json.loads(row[0])

    def read(self, stream: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._run("SELECT body FROM records WHERE stream = ? ORDER BY seq", (stream,)).fetchall()
        return [json.loads(r[0]) for r in rows]

    def close(self) -> None:
        with self._lock:
            if self._db is not None:
                self._db.close()
                self._db = None
