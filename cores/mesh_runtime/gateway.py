"""Tool gateway: what the model may see and call in one conversation.

Exposure = role AND phase AND core allowlist. Execute-tier tools cannot be registered at all.
No money argument may come from the model: a draft needs the one amount the buyer stated (draft guard), any
other tool an amount that the buyer stated or that the server returned under the same name.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterable
from typing import Any

from mesh_contracts.audit import AuditLog
from mesh_contracts.context import PHASES, ContextIssuer, RequestContext, narrow_phase
from mesh_contracts.errors import MeshError
from mesh_contracts.port import CorePort, ToolResult, ToolSpec
from mesh_runtime.bounded import BoundedTimeout, run_bounded
from mesh_runtime.draft_guard import DraftGuard, money_fields


def _reference(result: ToolResult) -> str:
    """What the trace keeps of a result: the cited sources, or the id under which an approver finds a draft."""
    if result.refs:
        return ",".join(result.refs)
    return str(result.value.get("approval_id", "")) if result.ok and isinstance(result.value, dict) else ""


class ToolGateway:
    def __init__(self, ctx: RequestContext, issuer: ContextIssuer, cores: Iterable[CorePort], audit: AuditLog,
                 draft_guard: DraftGuard = DraftGuard(), buyer_text: str = "", *, stated: Iterable[int] = (),
                 restricted: Callable[[], bool] = lambda: False) -> None:
        """`buyer_text` must already be redacted. Only tools that declare it receive it.
        `stated` holds the amounts the buyer wrote in this conversation, for tools that change nothing.
        `restricted` tells whether another message has restricted the conversation in the meantime."""
        self._buyer_text, self._stated, self._restricted = buyer_text, frozenset(stated), restricted
        self.ctx, self.audit, self._draft_guard = ctx, audit, draft_guard
        self._issuer = issuer
        self._returned: set[tuple[str, int]] = set()  # money fields of earlier results
        self._volatile: list[tuple[str, Any, ToolResult]] = []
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

    def _money_has_a_source(self, args: Any) -> bool:
        return all(type(v) is int and (v in self._stated or (k, v) in self._returned) for k, v in money_fields(args))

    def call(self, name: str, args: Any, *, budget_s: float | None = None) -> ToolResult:
        start = time.monotonic()
        route = self._routes.get(name) if isinstance(name, str) else None
        action = f"gateway.{name}" if route else "gateway.?"
        draft = route is not None and route[1].risk_tier == "draft"
        if draft and self.ctx.phase == PHASES[0] and self._restricted():
            self.narrow(PHASES[-1], "CONVERSATION_RESTRICTED")
        if route is None:
            result = ToolResult(False, "TOOL_UNKNOWN")
        elif not route[1].exposed_to(self.ctx):
            result = ToolResult(False, "TOOL_NOT_EXPOSED")
        elif draft and (verdict := self._draft_guard.verdict(args)) == "blocked":
            result = ToolResult(False, "DRAFT_AMOUNT_UNSTATED")
        elif not draft and not self._money_has_a_source(args):
            result = ToolResult(False, "AMOUNT_UNSOURCED")
        else:
            if draft and verdict == "exempt":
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
        if result.ok and name in route[0].volatile_tools:
            self._volatile.append((name, args, result))
        if result.ok:
            self._returned |= {(k, v) for k, v in money_fields(result.value) if type(v) is int}
        self.audit.record(self.ctx, action, "allowed" if result.ok else "denied", result.code, _reference(result),
                          duration_ms=round((time.monotonic() - start) * 1000))
        return result

    def facts_changed(self, *, budget_s: float) -> bool:
        """Repeat every lookup whose result can change. True if one differs or fails, so nothing stale is replied."""
        asked, self._volatile = self._volatile, []
        deadline = time.monotonic() + budget_s
        for name, args, old in asked:
            new = self.call(name, args, budget_s=max(0.0, deadline - time.monotonic()))
            if not new.ok or _without_time(new.value) != _without_time(old.value):
                self.audit.record(self.ctx, "gateway.recheck", "denied", "FACT_CHANGED", ",".join(old.refs))
                return True
        return False

    def facts_as_of(self) -> tuple[str, ...]:
        """Source and time of the changeable facts behind a reply, for the person who sends it."""
        return tuple(dict.fromkeys(f"{ref} {r.value['as_of']}" for _, _, r in self._volatile for ref in r.refs))


def _without_time(value: Any) -> dict[str, Any]:
    return {k: v for k, v in value.items() if k != "as_of"}
