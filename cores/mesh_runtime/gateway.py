"""Tool gateway: what the model may see and call in one conversation.

Exposure = role AND phase AND core allowlist. Execute-tier tools cannot be registered at all.
Money drafts also pass the draft guard, which by default refuses them.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from mesh_contracts.audit import AuditLog
from mesh_contracts.context import ContextIssuer, RequestContext, narrow_phase
from mesh_contracts.errors import MeshError
from mesh_contracts.port import CorePort, ToolResult, ToolSpec
from mesh_runtime.bounded import BoundedTimeout, run_bounded
from mesh_runtime.draft_guard import DraftGuard


class ToolGateway:
    def __init__(self, ctx: RequestContext, issuer: ContextIssuer, cores: Iterable[CorePort], audit: AuditLog,
                 draft_guard: DraftGuard = DraftGuard(), buyer_text: str = "") -> None:
        """`buyer_text` must already be redacted. Only tools that declare it receive it."""
        self._buyer_text = buyer_text
        self.ctx, self.audit, self._draft_guard = ctx, audit, draft_guard
        self._issuer = issuer
        self._routes: dict[str, tuple[CorePort, ToolSpec]] = {}
        for core in cores:
            for spec in core.tools.values():
                if spec.risk_tier == "execute" or spec.name in self._routes:
                    raise MeshError("TOOL_SPEC_INVALID", f"{spec.name}: execute tier or duplicate name")
                self._routes[spec.name] = (core, spec)

    def visible_tools(self) -> tuple[ToolSpec, ...]:
        return tuple(s for _, s in self._routes.values() if s.exposed_to(self.ctx))

    def narrow(self, phase: str, reason: str) -> None:
        try:
            self.ctx = narrow_phase(self.ctx, phase)
        except MeshError as e:
            self.audit.record(self.ctx, "gateway.phase", "denied", e.code)
            raise
        self.audit.record(self.ctx, "gateway.phase", "allowed", None, reason)

    def call(self, name: str, args: Any, *, budget_s: float | None = None) -> ToolResult:
        route = self._routes.get(name) if isinstance(name, str) else None
        action = f"gateway.{name}" if route else "gateway.?"
        if route is None:
            result = ToolResult(False, "TOOL_UNKNOWN")
        elif not route[1].exposed_to(self.ctx):
            result = ToolResult(False, "TOOL_NOT_EXPOSED")
        elif route[1].risk_tier == "draft" and (verdict := self._draft_guard.verdict(args)) == "blocked":
            result = ToolResult(False, "DRAFT_AMOUNT_UNSTATED")
        else:
            if route[1].risk_tier == "draft" and verdict == "exempt":
                self.audit.record(self.ctx, "gateway.draft_exempt", "info", None, name)
            core, spec = route
            limit = spec.timeout_ms / 1000
            if budget_s is not None:
                limit = min(limit, budget_s)
            token = self._issuer.token(self.ctx, core.core_id)
            extra = {"buyer_text": self._buyer_text} if name in core.buyer_text_tools else {}
            try:
                result = run_bounded(lambda: core.call(token, name, args, **extra), limit)
            except BoundedTimeout:
                unknown = spec.on_timeout == "unknown_no_retry"
                result = ToolResult(False, "TOOL_OUTCOME_UNKNOWN" if unknown else "TOOL_TIMEOUT")
        self.audit.record(self.ctx, action, "allowed" if result.ok else "denied", result.code, ",".join(result.refs))
        return result
