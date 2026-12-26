"""One buyer message in, one draft out: triage -> redact -> bounded loop -> draft for a human."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping

from mesh_contracts.audit import AuditLog
from mesh_contracts.context import ContextIssuer, RequestContext
from mesh_contracts.port import CorePort
from mesh_runtime.draft_guard import DraftGuard
from mesh_runtime.gateway import ToolGateway
from mesh_runtime.loop import HANDOFF_TOOL, AgentLoop
from mesh_runtime.text_guard import Redactor
from mesh_runtime.triage import HIGH, REVIEW, TriageResult
from mesh_support.queue import AWAITING_HUMAN, DraftReply, ReplyQueue


class SupportCopilot:
    def __init__(self, *, issuer: ContextIssuer, cores: Iterable[CorePort], loop: AgentLoop, redactor: Redactor,
                 triage: Callable[[str], TriageResult], fixed_replies: Mapping[str, str], audit: AuditLog,
                 queue: ReplyQueue, draft_policy: Callable[[RequestContext, str], DraftGuard]) -> None:
        self._draft_policy = draft_policy
        self._issuer, self._cores, self._loop, self._queue = issuer, tuple(cores), loop, queue
        self._redactor, self._triage, self._fixed, self._audit = redactor, triage, dict(fixed_replies), audit

    def draft(self, ctx: RequestContext, text: str) -> DraftReply:
        """Idempotent per trace: a message whose draft is already stored is not answered twice."""
        return self._queue.get(ctx, ctx.trace_id) or self._queue.put(ctx, self._draft(ctx, text))

    def _draft(self, ctx: RequestContext, text: str) -> DraftReply:
        # The model provider is an external party: personal data is removed before the call.
        redacted = self._redactor(text).text
        gateway = ToolGateway(ctx, self._issuer, self._cores, self._audit, self._draft_policy(ctx, text), redacted)
        t = self._triage(text)
        self._audit.record(ctx, "support.triage", "info", None, f"{t.tier}:{','.join(t.reasons)}:{t.policy_version}")
        fixed = self._fixed[ctx.locale]
        if t.tier == HIGH:
            handed = gateway.call(HANDOFF_TOOL, {"reason": "TRIAGED"}).ok
            return DraftReply(ctx.trace_id, AWAITING_HUMAN, "TRIAGED", t.tier, fixed, (), (), handed)
        if t.tier == REVIEW:
            gateway.narrow("escalated", ",".join(t.reasons))
        r = self._loop.run(gateway, redacted, fixed)
        handed = r.handed_off
        if t.tier == REVIEW and not handed:
            handed = gateway.call(HANDOFF_TOOL, {"reason": "REVIEW"}).ok
        approvals = tuple(res.value["approval_id"] for _, res in r.results
                          if res.ok and isinstance(res.value, dict) and "approval_id" in res.value)
        return DraftReply(ctx.trace_id, AWAITING_HUMAN, r.outcome, t.tier, r.text, r.citations, approvals, handed)
