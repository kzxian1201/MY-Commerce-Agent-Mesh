"""Asset registry. Records are durable in the journal, redacted bytes in a store that can delete.

The journal never forgets, so bytes do not go there: erasure has to be real. Only redacted text is stored.
There is no raw store.

A conversation, everything derived from it and every exact copy may serve retrieval or evaluation, not both.
Otherwise the evaluation would ask for answers that were put into the index beforehand.
"""

from __future__ import annotations

import hashlib
import secrets
import threading
from collections.abc import Callable, Iterable
from typing import Any, Protocol

from mesh_contracts.audit import AuditLog
from mesh_contracts.context import Clock, RequestContext, utc_now
from mesh_contracts.errors import MeshError
from mesh_contracts.journal import Journal, MemoryJournal
from mesh_contracts.schema import problems

REVIEWER_ROLES = ("finance_approver", "owner")
STREAM = "asset"
EXCLUSIVE = frozenset({"retrieval", "eval"})
FROM_BUYERS = ("conversation", "badcase")  # kinds that must name the conversation they come from


class Blobs(Protocol):
    def put(self, key: str, body: bytes) -> None: ...

    def get(self, key: str) -> bytes | None: ...

    def delete(self, key: str) -> None: ...

    def keys(self) -> list[str]: ...


class MemoryBlobs:
    def __init__(self) -> None:
        self._rows: dict[str, bytes] = {}

    def put(self, key: str, body: bytes) -> None:
        self._rows[key] = body

    def get(self, key: str) -> bytes | None:
        return self._rows.get(key)

    def delete(self, key: str) -> None:
        self._rows.pop(key, None)

    def keys(self) -> list[str]:
        return list(self._rows)


def split_conflicts(records: Iterable[dict[str, Any]]) -> list[tuple[str, ...]]:
    """Groups of assets that serve both retrieval and evaluation. Empty means the two are separate.

    A group is a conversation with everything derived from it. Erased assets still link their relatives but
    serve no use. Exact copies in different groups are compared one by one, so that a frequent short message does
    not tie unrelated conversations together.
    """
    rows = list(records)
    parent = {r["asset_id"]: r["asset_id"] for r in rows}

    def root(x: str) -> str:
        while parent[x] != x:
            x = parent[x]
        return x

    first: dict[tuple[str, ...], str] = {}
    for r in rows:
        links = [p for p in r.get("derived_from", ()) if p in parent]
        if ref := r["source"].get("conversation_ref"):
            links.append(first.setdefault((r["tenant_id"], r["shop_id"], ref), r["asset_id"]))
        for other in links:
            parent[root(r["asset_id"])] = root(other)
    groups: dict[tuple[str, ...], list[dict[str, Any]]] = {}
    for r in rows:
        if r["status"] not in ("erased", "rejected"):
            groups.setdefault(("group", root(r["asset_id"])), []).append(r)
            groups.setdefault(("copy", r["tenant_id"], r["shop_id"], r["sha256"]), []).append(r)
    bad = {tuple(sorted(r["asset_id"] for r in g)) for g in groups.values() if EXCLUSIVE <= {u for r in g for u in r["usage"]["allowed"]}}
    return sorted(bad)


def stored_records(journal: Journal) -> dict[str, dict[str, Any]]:
    """Latest version of every record."""
    return {r["asset_id"]: r for r in journal.read(STREAM)}


class AssetRegistry:
    def __init__(self, redact: Callable[[str], Any], audit: AuditLog, clock: Clock = utc_now, *,
                 journal: Journal | None = None, blobs: Blobs | None = None) -> None:
        self._redact, self._audit, self._clock = redact, audit, clock
        self._journal, self._blobs, self._lock = journal or MemoryJournal(), blobs if blobs is not None else MemoryBlobs(), threading.RLock()
        self._records = stored_records(self._journal)
        # A crash between two steps leaves bytes without a live record. They are removed, never adopted.
        for key in self._blobs.keys():
            if self._records.get(key, {"status": "erased"})["status"] == "erased":
                self._blobs.delete(key)

    def records(self) -> tuple[dict[str, Any], ...]:
        with self._lock:
            return tuple(self._records.values())

    def _get(self, ctx: RequestContext, asset_id: str) -> dict[str, Any]:
        r = self._records.get(asset_id)
        if r is None or (r["tenant_id"], r["shop_id"]) != (ctx.tenant_id, ctx.shop_id):
            raise MeshError("SCOPE_NOT_FOUND")
        return r

    @staticmethod
    def _check(record: dict[str, Any]) -> None:
        errs = problems("asset-record", record)
        if errs:
            raise MeshError("ASSET_INVALID", "; ".join(errs))

    def _put(self, record: dict[str, Any]) -> None:
        self._check(record)
        self._journal.append(STREAM, record)
        self._records[record["asset_id"]] = record

    def register_text(self, ctx: RequestContext, text: str, *, kind: str, origin: str, ref: str, basis: str,
                      allowed: Iterable[str], derived_from: Iterable[str] = (), conversation_ref: str | None = None) -> dict[str, Any]:
        """`conversation_ref` defaults to the conversation of the context for texts that come from buyers."""
        parents, allowed = list(derived_from), list(allowed)
        if kind in FROM_BUYERS:
            conversation_ref = conversation_ref or ctx.conversation_ref
            if conversation_ref is None:
                raise MeshError("ASSET_INVALID", "a text from a buyer needs its conversation")
        red = self._redact(text)
        body = red.text.encode("utf-8")
        source = {"origin": origin, "ref": ref, "channel_id": ctx.channel_id}
        if conversation_ref is not None:
            source["conversation_ref"] = conversation_ref
        record = {
            "schema_version": "1.1.0", "asset_id": "as-" + secrets.token_hex(16), "version": 1, "kind": kind, "modality": "text",
            "tenant_id": ctx.tenant_id, "shop_id": ctx.shop_id, "sha256": hashlib.sha256(body).hexdigest(), "byte_size": len(body),
            "media_type": "text/plain", "source": source, "trust": "untrusted",
            "pii_status": "redacted" if red.kinds else "none_found", "usage": {"basis": basis, "allowed": allowed}, "status": "pending",
            "derived_from": parents, "created_at": self._clock().isoformat(), "trace_id": ctx.trace_id,
        }
        with self._lock:
            for p in parents:
                parent = self._get(ctx, p)
                if parent["status"] == "erased" or not set(allowed) <= set(parent["usage"]["allowed"]):
                    raise MeshError("ASSET_USE_DENIED", "a derived asset cannot widen its parent's use")
            self._check(record)
            if any(record["asset_id"] in group for group in split_conflicts([*self._records.values(), record])):
                self._audit.record(ctx, "asset.register", "denied", "ASSET_SPLIT_CONFLICT", record["sha256"])
                raise MeshError("ASSET_SPLIT_CONFLICT")
            self._blobs.put(record["asset_id"], body)  # first, so a stored record always has its bytes
            self._put(record)
        self._audit.record(ctx, "asset.register", "allowed", None, record["asset_id"])
        return dict(record)

    def approve(self, ctx: RequestContext, asset_id: str) -> dict[str, Any]:
        if ctx.role not in REVIEWER_ROLES:
            raise MeshError("SCOPE_ROLE_DENIED")
        with self._lock:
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
        body = self._blobs.get(asset_id)
        if body is None or hashlib.sha256(body).hexdigest() != r["sha256"]:
            raise MeshError("ASSET_INVALID", "stored bytes do not match the digest")
        return body

    def erase(self, ctx: RequestContext, asset_id: str) -> tuple[str, ...]:
        """Erase an asset and everything derived from it. Records stay as tombstones, bytes do not."""
        with self._lock:
            self._get(ctx, asset_id)
            doomed, grew = {asset_id}, True
            while grew:
                more = {i for i, r in self._records.items() if set(r["derived_from"]) & doomed} - doomed
                doomed |= more
                grew = bool(more)
            for i in sorted(doomed):
                self._put({**self._records[i], "status": "erased", "usage": {**self._records[i]["usage"], "allowed": []}})
                self._blobs.delete(i)  # after the tombstone: a crash in between is finished at the next start
                self._audit.record(ctx, "asset.erase", "allowed", None, i)
        return tuple(sorted(doomed))
