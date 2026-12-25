"""Support core port: the handoff queue. One entry per message; the first reason is kept."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict, dataclass
from typing import Any

from mesh_contracts.context import RequestContext
from mesh_contracts.journal import Journal, MemoryJournal
from mesh_contracts.port import CorePort, ToolResult

SPECS = [{
    "name": "handoff.human", "version": "1.0.0", "core_id": "support",
    "description": "Pass the conversation to a human agent. Use when unsure or when a rule does not cover the case.",
    "risk_tier": "handoff", "model_exposable": True,
    "roles": ["viewer", "agent", "finance_approver", "owner"], "phases": ["intake", "escalated"],
    "args_schema": {"type": "object", "additionalProperties": False, "required": ["reason"],
                    "properties": {"reason": {"type": "string", "minLength": 1, "maxLength": 300}}},
    "timeout_ms": 2000, "on_timeout": "error",
}]


@dataclass(frozen=True)
class Handoff:
    trace_id: str
    tenant_id: str
    shop_id: str
    reason: str


class SupportCore(CorePort):
    def __init__(self, key: bytes, *, journal: Journal | None = None, redact: Callable[[str], str] = str, **kw: Any) -> None:
        super().__init__("support", key, SPECS, **kw)
        self._journal, self._redact = journal or MemoryJournal(), redact

    def _dispatch(self, ctx: RequestContext, token: str, name: str, args: dict[str, Any]) -> ToolResult:
        h = Handoff(ctx.trace_id, ctx.tenant_id, ctx.shop_id, self._redact(args["reason"]))
        self._journal.append("handoff", asdict(h), ctx.trace_id)
        return ToolResult(True, value="queued")

    def handoffs(self, ctx: RequestContext) -> tuple[Handoff, ...]:
        return tuple(h for h in (Handoff(**r) for r in self._journal.read("handoff")) if (h.tenant_id, h.shop_id) == (ctx.tenant_id, ctx.shop_id))
