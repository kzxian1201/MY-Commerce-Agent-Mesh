"""In-memory asset registry. Only redacted bytes are stored; there is no raw store in Phase 1."""

from __future__ import annotations

import hashlib
import secrets
from collections.abc import Callable, Iterable
from typing import Any

from mesh_contracts.audit import AuditLog
from mesh_contracts.context import Clock, RequestContext, utc_now
from mesh_contracts.errors import MeshError
from mesh_contracts.schema import problems

REVIEWER_ROLES = ("finance_approver", "owner")


class AssetRegistry:
    def __init__(self, redact: Callable[[str], Any], audit: AuditLog, clock: Clock = utc_now) -> None:
        self._redact, self._audit, self._clock = redact, audit, clock
        self._records: dict[str, dict[str, Any]] = {}
        self._bytes: dict[str, bytes] = {}

    def _get(self, ctx: RequestContext, asset_id: str) -> dict[str, Any]:
        r = self._records.get(asset_id)
        if r is None or (r["tenant_id"], r["shop_id"]) != (ctx.tenant_id, ctx.shop_id):
            raise MeshError("SCOPE_NOT_FOUND")
        return r

    def _put(self, record: dict[str, Any]) -> None:
        errs = problems("asset-record", record)
        if errs:
            raise MeshError("ASSET_INVALID", "; ".join(errs))
        self._records[record["asset_id"]] = record

    def register_text(self, ctx: RequestContext, text: str, *, kind: str, origin: str, ref: str, basis: str,
                      allowed: Iterable[str], derived_from: Iterable[str] = ()) -> dict[str, Any]:
        parents = list(derived_from)
        allowed = list(allowed)
        for p in parents:
            parent = self._get(ctx, p)
            if parent["status"] == "erased" or not set(allowed) <= set(parent["usage"]["allowed"]):
                raise MeshError("ASSET_USE_DENIED", "a derived asset cannot widen its parent's use")
        red = self._redact(text)
        body = red.text.encode("utf-8")
        record = {
            "schema_version": "1.0.0", "asset_id": "as-" + secrets.token_hex(16), "version": 1, "kind": kind, "modality": "text",
            "tenant_id": ctx.tenant_id, "shop_id": ctx.shop_id, "sha256": hashlib.sha256(body).hexdigest(), "byte_size": len(body),
            "media_type": "text/plain", "source": {"origin": origin, "ref": ref, "channel_id": ctx.channel_id}, "trust": "untrusted",
            "pii_status": "redacted" if red.kinds else "none_found", "usage": {"basis": basis, "allowed": allowed}, "status": "pending",
            "derived_from": parents, "created_at": self._clock().isoformat(), "trace_id": ctx.trace_id,
        }
        self._put(record)
        self._bytes[record["asset_id"]] = body
        self._audit.record(ctx, "asset.register", "allowed", None, record["asset_id"])
        return dict(record)

    def approve(self, ctx: RequestContext, asset_id: str) -> dict[str, Any]:
        if ctx.role not in REVIEWER_ROLES:
            raise MeshError("SCOPE_ROLE_DENIED")
        r = self._get(ctx, asset_id)
        if r["status"] != "pending":
            raise MeshError("ASSET_INVALID", f"cannot approve from {r['status']}")
        self._put({**r, "status": "approved", "trust": "human_reviewed"})
        self._audit.record(ctx, "asset.approve", "allowed", None, asset_id)
        return dict(self._records[asset_id])

    def read_for(self, ctx: RequestContext, asset_id: str, purpose: str) -> bytes:
        r = self._get(ctx, asset_id)
        if r["status"] != "approved" or purpose not in r["usage"]["allowed"]:
            self._audit.record(ctx, "asset.read", "denied", "ASSET_USE_DENIED", asset_id)
            raise MeshError("ASSET_USE_DENIED")
        body = self._bytes[asset_id]
        if hashlib.sha256(body).hexdigest() != r["sha256"]:
            raise MeshError("ASSET_INVALID", "stored bytes do not match the digest")
        return body

    def erase(self, ctx: RequestContext, asset_id: str) -> tuple[str, ...]:
        """Erase an asset and everything derived from it. Records stay as tombstones."""
        self._get(ctx, asset_id)
        doomed, grew = {asset_id}, True
        while grew:
            more = {i for i, r in self._records.items() if set(r["derived_from"]) & doomed} - doomed
            doomed |= more
            grew = bool(more)
        for i in doomed:
            self._bytes.pop(i, None)
            self._put({**self._records[i], "status": "erased", "usage": {**self._records[i]["usage"], "allowed": []}})
        self._audit.record(ctx, "asset.erase", "allowed", None, ",".join(sorted(doomed)))
        return tuple(sorted(doomed))
