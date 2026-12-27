"""Files for asset bytes. Unlike the journal this store can delete. Contents are redacted but not encrypted."""

from __future__ import annotations

import os
import re
from pathlib import Path

from mesh_contracts.errors import MeshError

_KEY = re.compile(r"as-[0-9a-f]{32}\Z")


class FileBlobs:
    def __init__(self, directory: Path) -> None:
        self._dir = directory
        try:
            directory.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            raise MeshError("STORE_UNAVAILABLE", type(e).__name__) from None

    def _path(self, key: str) -> Path:
        if not _KEY.match(key):
            raise MeshError("ASSET_INVALID", "bad key")
        return self._dir / key

    def put(self, key: str, body: bytes) -> None:
        path, tmp = self._path(key), self._dir / f"{key}.tmp"
        try:
            with tmp.open("wb") as f:
                f.write(body)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)
        except OSError as e:
            raise MeshError("STORE_UNAVAILABLE", type(e).__name__) from None

    def get(self, key: str) -> bytes | None:
        try:
            return self._path(key).read_bytes()
        except FileNotFoundError:
            return None

    def delete(self, key: str) -> None:
        for p in (self._path(key), self._dir / f"{key}.tmp"):
            p.unlink(missing_ok=True)

    def keys(self) -> list[str]:
        return sorted({p.name.removesuffix(".tmp") for p in self._dir.iterdir() if _KEY.match(p.name.removesuffix(".tmp"))})
