"""Append-only record store used by the audit trail, inbox and queues.

There is no update and no delete: a state change is a new record in another stream. A key is unique
within its stream, which makes "first writer wins" one atomic step.
"""

from __future__ import annotations

import json
import threading
from typing import Any, Protocol


class Journal(Protocol):
    def append(self, stream: str, record: dict[str, Any], key: str | None = None) -> bool:
        """Store the record. False (and nothing stored) if the key already exists in the stream."""

    def get(self, stream: str, key: str) -> dict[str, Any] | None: ...

    def read(self, stream: str) -> list[dict[str, Any]]: ...


class MemoryJournal:
    """For tests and for runs without a state directory. Lost when the process ends."""

    def __init__(self) -> None:
        self._rows: dict[str, list[str]] = {}
        self._keys: dict[tuple[str, str], str] = {}
        self._lock = threading.Lock()

    def append(self, stream: str, record: dict[str, Any], key: str | None = None) -> bool:
        body = json.dumps(record)  # same copy semantics as the file store
        with self._lock:
            if key is not None:
                if (stream, key) in self._keys:
                    return False
                self._keys[stream, key] = body
            self._rows.setdefault(stream, []).append(body)
            return True

    def get(self, stream: str, key: str) -> dict[str, Any] | None:
        with self._lock:
            body = self._keys.get((stream, key))
        return None if body is None else json.loads(body)

    def read(self, stream: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = list(self._rows.get(stream, ()))
        return [json.loads(r) for r in rows]
