"""Model-call quota per shop. A shop without a configured quota is denied, never unlimited."""

from __future__ import annotations

import threading
from collections.abc import Mapping

from mesh_contracts.context import RequestContext
from mesh_contracts.errors import MeshError


class Quota:
    """In-memory counter for the process lifetime. A daily reset needs a shared store (Phase 2)."""

    def __init__(self, limits: Mapping[tuple[str, str], int]) -> None:
        self._limits, self._used, self._lock = dict(limits), {}, threading.Lock()

    def take(self, ctx: RequestContext) -> None:
        key = (ctx.tenant_id, ctx.shop_id)
        with self._lock:
            if key not in self._limits:
                raise MeshError("QUOTA_MISSING")
            if self._used.get(key, 0) >= self._limits[key]:
                raise MeshError("QUOTA_EXCEEDED")
            self._used[key] = self._used.get(key, 0) + 1
