"""Core port for the external returns-guard process.

Phase 1 exposes three of its seven assistant tools. Policy search and handoff belong to mesh cores;
coupon drafts and settlement checks are outside the first slice.

The pinned kernel knows neither buyers nor delivery dates. Both are checked here, before anything is sent:
the order must belong to the buyer in the context, and a draft must be inside the return window.
"""

from __future__ import annotations

import hashlib
import json
import os
import queue
import subprocess
import sys
import threading
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from adapters.returns_guard.checkout import ROOT, ensure_checkout
from adapters.returns_guard.orders import OrderDirectory
from mesh_contracts.context import RequestContext, utc_now
from mesh_contracts.errors import ERROR_CODES, MeshError
from mesh_contracts.journal import Journal, MemoryJournal
from mesh_contracts.port import CorePort, ToolResult

CORE_ID = "returns_guard"
_STAFF = ["agent", "finance_approver", "owner"]
_ORDER = {"type": "string", "pattern": "^[A-Za-z0-9-]{1,64}$"}
SPECS = [
    {"name": "order.balance", "version": "1.0.0", "core_id": CORE_ID, "needs_buyer": True, "description": "Refundable balance of an order, in minor units.",
     "risk_tier": "read", "model_exposable": True, "roles": ["viewer", *_STAFF], "phases": ["intake", "escalated"],
     "args_schema": {"type": "object", "additionalProperties": False, "required": ["order_id"], "properties": {"order_id": _ORDER}},
     "timeout_ms": 5000, "on_timeout": "error"},
    {"name": "refund.status", "version": "1.0.0", "core_id": CORE_ID, "needs_buyer": True, "description": "Status of an existing refund.",
     "risk_tier": "read", "model_exposable": True, "roles": ["viewer", *_STAFF], "phases": ["intake", "escalated"],
     "args_schema": {"type": "object", "additionalProperties": False, "required": ["refund_id"], "properties": {"refund_id": _ORDER}},
     "timeout_ms": 5000, "on_timeout": "error"},
    {"name": "refund.draft", "version": "1.0.0", "core_id": CORE_ID, "needs_buyer": True,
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


def warning(checks: Mapping[str, Any] | None) -> str:
    """The unverified items as one short prefix for a person."""
    if not checks:
        return ""
    open_items = [text for failed, text in (
        (checks["seal_status_verified"] is not True, "seal not verified"),
        (checks["activation_status"] == "unknown", "activation unknown"),
        (checks["channel_terms_confirmed"] is not True, "channel terms not confirmed")) if failed]
    return f"[CHECK FIRST: {', '.join(open_items)}]" if open_items else ""


class ReturnsGuardCore(CorePort):
    buyer_text_tools = frozenset({"refund.draft"})  # the buyer's words choose the return policy, not the model

    def __init__(self, key: bytes, *, pack_id: str, channel_map: Mapping[str, str], orders: OrderDirectory,
                 window_days: Callable[[RequestContext, str], int | None],
                 needs_person: Callable[[RequestContext, str], bool], terms_confirmed: Callable[[RequestContext, str], bool], journal: Journal | None = None, store: Path | None = None, start_timeout_s: float = 30.0, **kw: Any) -> None:
        super().__init__(CORE_ID, key, SPECS, **kw)
        self._orders, self._window_days, self._needs_person, self._terms_confirmed = orders, window_days, needs_person, terms_confirmed
        self._journal = journal or MemoryJournal()
        env = {k: os.environ[k] for k in ("SYSTEMROOT", "PATH", "TEMP", "TMP") if k in os.environ}  # no credentials are passed on
        self._proc = subprocess.Popen(
            [sys.executable, "-I", "-B", "-X", "utf8", str(Path(__file__).with_name("worker.py")), str(ensure_checkout()), str(ROOT / "cores")],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env, text=True, encoding="utf-8")
        self._lock, self._next = threading.Lock(), 0
        self._waiting: dict[int, queue.Queue[dict[str, Any] | None]] = {}
        self._ready: queue.Queue[dict[str, Any] | None] = queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()
        real = utc_now()  # read first, so rounding can only put the child ahead of the issue time
        offset = 0.0 if self._clock is utc_now else (self._clock() - real).total_seconds()
        try:
            self._send({"key": key.hex(), "pack": pack_id, "channel_map": dict(channel_map), "orders": [{k: o[k] for k in ("tenant_id", "shop_id", "order_id", "captured_minor")} for o in orders.rows],
                        "store": str(store) if store else None, "clock_offset_s": offset})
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

    def _check_owner(self, ctx: RequestContext, name: str, args: dict[str, Any]) -> None:
        if name != "refund.status":
            self._orders.owned(ctx, args["order_id"])
            return
        # Refunds made outside the mesh have no owner on record, so they are not found either.
        row = self._journal.get("refund.owner", args["refund_id"])
        if row != {"buyer_ref": ctx.buyer_ref, "tenant_id": ctx.tenant_id, "shop_id": ctx.shop_id}:
            raise MeshError("SCOPE_NOT_FOUND")

    def _check_window(self, ctx: RequestContext, order_id: str, buyer_text: str) -> None:
        delivered, days = self._orders.owned(ctx, order_id)["delivered_at"], self._window_days(ctx, buyer_text)
        if delivered is None or days is None:
            raise MeshError("RETURN_WINDOW_UNKNOWN")
        if self._clock() > datetime.fromisoformat(delivered) + timedelta(days=days):
            raise MeshError("RETURN_WINDOW_CLOSED")

    def _check_goods(self, ctx: RequestContext, buyer_text: str) -> None:
        """Opened or activated goods, for example. The server only knows what the buyer wrote; the approver still looks."""
        if self._needs_person(ctx, buyer_text):
            raise MeshError("RETURN_NEEDS_PERSON")

    def _return_checks(self, ctx: RequestContext, buyer_text: str) -> dict[str, Any]:
        """What nobody has verified. The mesh receives words only: no photo, serial number or activation record.

        So the first three are constants today. They may change only together with a source that proves them.
        """
        return {"seal_status_verified": False, "activation_status": "unknown", "evidence": "buyer_words_only",
                "channel_terms_confirmed": self._terms_confirmed(ctx, buyer_text)}

    def _dispatch(self, ctx: RequestContext, token: str, name: str, args: dict[str, Any]) -> ToolResult:
        spec = self.tools[name]
        self._check_owner(ctx, name, args)
        if name == "refund.draft":
            self._check_goods(ctx, args["buyer_text"])  # first: it says more than an unknown or closed window
            self._check_window(ctx, args["order_id"], args["buyer_text"])
            checks = self._return_checks(ctx, args["buyer_text"])
            args = {k: v for k, v in args.items() if k != "buyer_text"}
            # The approver decides in the kernel's own queue and sees only its payload, so the warning travels in the reason.
            args["reason"] = f"{warning(checks)} {args['reason']}".strip()
            args["refund_id"] = refund_id_for(ctx, args["order_id"])
            # Written before the request, so a draft whose answer is lost still has an owner.
            self._journal.append("refund.owner", {"buyer_ref": ctx.buyer_ref, "tenant_id": ctx.tenant_id, "shop_id": ctx.shop_id}, args["refund_id"])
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
            return ToolResult(True, value={**msg["value"], "refund_id": args["refund_id"], "amount_minor": args["amount_minor"], "order_id": args["order_id"], "return_checks": checks},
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
