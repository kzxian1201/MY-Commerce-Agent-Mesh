"""Core port for the external returns-guard process.

Phase 1 exposes three of its seven assistant tools. Policy search and handoff belong to mesh cores;
coupon drafts and settlement checks are outside the first slice.
"""

from __future__ import annotations

import hashlib
import json
import os
import queue
import subprocess
import sys
import threading
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from adapters.returns_guard.checkout import ROOT, ensure_checkout
from mesh_contracts.context import RequestContext
from mesh_contracts.errors import ERROR_CODES, MeshError
from mesh_contracts.port import CorePort, ToolResult

CORE_ID = "returns_guard"
_STAFF = ["agent", "finance_approver", "owner"]
_ORDER = {"type": "string", "pattern": "^[A-Za-z0-9-]{1,64}$"}
SPECS = [
    {"name": "order.balance", "version": "1.0.0", "core_id": CORE_ID, "description": "Refundable balance of an order, in minor units.",
     "risk_tier": "read", "model_exposable": True, "roles": ["viewer", *_STAFF], "phases": ["intake", "escalated"],
     "args_schema": {"type": "object", "additionalProperties": False, "required": ["order_id"], "properties": {"order_id": _ORDER}},
     "timeout_ms": 5000, "on_timeout": "error"},
    {"name": "refund.status", "version": "1.0.0", "core_id": CORE_ID, "description": "Status of an existing refund.",
     "risk_tier": "read", "model_exposable": True, "roles": ["viewer", *_STAFF], "phases": ["intake", "escalated"],
     "args_schema": {"type": "object", "additionalProperties": False, "required": ["refund_id"], "properties": {"refund_id": _ORDER}},
     "timeout_ms": 5000, "on_timeout": "error"},
    {"name": "refund.draft", "version": "1.0.0", "core_id": CORE_ID,
     "description": "Draft a refund for human approval. Amount in minor units. This does not refund anything.",
     "risk_tier": "draft", "model_exposable": True, "roles": _STAFF, "phases": ["intake"],
     "args_schema": {"type": "object", "additionalProperties": False, "required": ["order_id", "amount_minor", "reason"],
                     "properties": {"order_id": _ORDER, "amount_minor": {"type": "integer", "minimum": 1},
                                    "reason": {"type": "string", "minLength": 1, "maxLength": 300}}},
     "timeout_ms": 5000, "on_timeout": "unknown_no_retry"},
]


def refund_id_for(ctx: RequestContext, order_id: str) -> str:
    """Server-side idempotency key: one refund draft per order per inbound message.

    The model never chooses it. A repeat with another amount is refused by the ledger.
    """
    raw = "\0".join((ctx.tenant_id, ctx.shop_id, ctx.trace_id, order_id))
    return "rf-" + hashlib.sha256(raw.encode()).hexdigest()[:32]


class ReturnsGuardCore(CorePort):
    def __init__(self, key: bytes, *, pack_id: str, channel_map: Mapping[str, str], orders: Iterable[dict[str, Any]],
                 store: Path | None = None, start_timeout_s: float = 30.0, **kw: Any) -> None:
        super().__init__(CORE_ID, key, SPECS, **kw)
        env = {k: os.environ[k] for k in ("SYSTEMROOT", "PATH", "TEMP", "TMP") if k in os.environ}  # no credentials are passed on
        self._proc = subprocess.Popen(
            [sys.executable, "-I", "-B", "-X", "utf8", str(Path(__file__).with_name("worker.py")), str(ensure_checkout()), str(ROOT / "cores")],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env, text=True, encoding="utf-8")
        self._lock, self._next = threading.Lock(), 0
        self._waiting: dict[int, queue.Queue[dict[str, Any] | None]] = {}
        self._ready: queue.Queue[dict[str, Any] | None] = queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()
        try:
            self._send({"key": key.hex(), "pack": pack_id, "channel_map": dict(channel_map), "orders": list(orders),
                        "store": str(store) if store else None})
            if self._ready.get(timeout=start_timeout_s) is None:
                raise MeshError("EXTERNAL_UNAVAILABLE", "worker did not start")
        except (queue.Empty, MeshError):
            self.close()
            raise MeshError("EXTERNAL_UNAVAILABLE", "worker did not start") from None

    def _send(self, obj: dict[str, Any]) -> None:
        try:
            self._proc.stdin.write(json.dumps(obj) + "\n")
            self._proc.stdin.flush()
        except (OSError, ValueError):
            raise MeshError("EXTERNAL_UNAVAILABLE") from None

    def _read(self) -> None:
        for line in self._proc.stdout:
            msg = json.loads(line)
            if msg.get("ready"):
                self._ready.put(msg)
                continue
            with self._lock:
                box = self._waiting.pop(msg.get("id"), None)
            if box:  # a late answer to an abandoned call is dropped
                box.put(msg)
        with self._lock:
            boxes, self._waiting = list(self._waiting.values()), {}
        for box in [*boxes, self._ready]:
            box.put(None)

    def _dispatch(self, ctx: RequestContext, token: str, name: str, args: dict[str, Any]) -> ToolResult:
        spec = self.tools[name]
        if name == "refund.draft":
            args = {**args, "refund_id": refund_id_for(ctx, args["order_id"])}
        if self._proc.poll() is not None:
            raise MeshError("EXTERNAL_UNAVAILABLE")
        box: queue.Queue[dict[str, Any] | None] = queue.Queue()
        lost = "TOOL_OUTCOME_UNKNOWN" if spec.on_timeout == "unknown_no_retry" else "TOOL_TIMEOUT"
        with self._lock:
            self._next += 1
            rid = self._next
            self._waiting[rid] = box
            try:
                self._send({"id": rid, "op": "call", "token": token, "tool": name, "args": args})
            except MeshError:
                self._waiting.pop(rid, None)
                raise MeshError(lost) from None  # a partly written request may still have been read
        try:
            msg = box.get(timeout=spec.timeout_ms / 1000)
        except queue.Empty:
            msg = None
            with self._lock:
                self._waiting.pop(rid, None)
        if msg is None:
            raise MeshError(lost)
        if not msg["ok"]:
            if msg["code"] in ERROR_CODES:
                return ToolResult(False, msg["code"])
            return ToolResult(False, "EXTERNAL_DENIED", value={"external_code": msg["code"]})
        if name == "refund.draft":
            return ToolResult(True, value={**msg["value"], "refund_id": args["refund_id"], "amount_minor": args["amount_minor"]},
                              evidence=("refund.drafted",))
        if name == "refund.status":
            return ToolResult(True, value=msg["value"], evidence=(f"refund.{msg['value']}",))
        return ToolResult(True, value={"refundable_minor": msg["value"]}, evidence=("order.found",))

    def close(self) -> None:
        """Close stdin so the worker leaves its loop and releases the store; kill only our own child."""
        try:
            self._proc.stdin.close()
        except OSError:
            pass
        try:
            self._proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self._proc.kill()
            self._proc.wait()
