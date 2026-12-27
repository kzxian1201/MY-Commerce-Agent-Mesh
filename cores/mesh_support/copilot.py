"""One buyer message in, one draft out: triage -> redact -> bounded loop -> draft for a human.

A message that triage restricts also restricts every later message of its conversation.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping

from mesh_contracts.audit import AuditLog
from mesh_contracts.context import ContextIssuer, RequestContext
from mesh_contracts.port import CorePort
from mesh_runtime.draft_guard import DraftGuard
from mesh_runtime.gateway import ToolGateway
from mesh_runtime.loop import HANDOFF_TOOL, AgentLoop
from mesh_runtime.text_guard import Redactor
from mesh_runtime.triage import HIGH, NORMAL, REVIEW, TriageResult
from mesh_support.memory import ConversationMemory
from mesh_support.queue import AWAITING_HUMAN, DraftReply, ReplyQueue

# No confirmed policy covers the question. The buyer is told so, without a time limit, and a person answers.
UNCONFIRMED = ("NO_RESULT_FOUND", "POLICY_UNSURE", "RETURN_WINDOW_UNKNOWN")


class SupportCopilot:
    def __init__(self, *, issuer: ContextIssuer, cores: Iterable[CorePort], loop: AgentLoop, redactor: Redactor,
                 triage: Callable[[str], TriageResult], fixed_replies: Mapping[str, str], unconfirmed_replies: Mapping[str, str], audit: AuditLog,
                 queue: ReplyQueue, draft_policy: Callable[[RequestContext, str], DraftGuard], memory: ConversationMemory) -> None:
        self._draft_policy, self._memory = draft_policy, memory
        self._issuer, self._cores, self._loop, self._queue = issuer, tuple(cores), loop, queue
        self._redactor, self._triage, self._fixed, self._unconfirmed, self._audit = redactor, triage, dict(fixed_replies), dict(unconfirmed_replies), audit

    def draft(self, ctx: RequestContext, text: str) -> DraftReply:
        """Idempotent per trace: a message whose draft is already stored is not answered twice."""
        if stored := self._queue.get(ctx, ctx.trace_id):
            return stored
        draft = self._queue.put(ctx, self._draft(ctx, text))
        self._audit.record(ctx, "support.reply", "info", None, draft.outcome)
        return draft

    def _draft(self, ctx: RequestContext, text: str) -> DraftReply:
        # The model provider is an external party: personal data is removed before the call.
        redacted = self._redactor(text).text
        self._memory.remember(ctx, redacted)
        history = self._memory.window(ctx)
        said = "\n".join([*(m["content"] for m in history if m["role"] == "buyer"), text])
        t = self._triage(text)
        if t.tier != NORMAL:
            self._memory.restrict(ctx, t.reasons)
        elif self._memory.restricted(ctx):
            t = TriageResult(REVIEW, ("CONVERSATION_RESTRICTED",), t.policy_version)
        # A draft needs its amount in this very message. Looking something up may use one from earlier in the window.
        gateway = ToolGateway(ctx, self._issuer, self._cores, self._audit, self._draft_policy(ctx, text), redacted,
                              stated=self._draft_policy(ctx, said).stated - {None}, restricted=lambda: self._memory.restricted(ctx))
        self._audit.record(ctx, "support.triage", "info", None, f"{t.tier}:{','.join(t.reasons)}:{t.policy_version}")
        fixed = self._fixed[ctx.locale]
        if t.tier == HIGH:
            handed = gateway.call(HANDOFF_TOOL, {"reason": "TRIAGED"}).ok
            return DraftReply(ctx.trace_id, AWAITING_HUMAN, "TRIAGED", t.tier, fixed, (), (), handed)
        if t.tier == REVIEW:
            gateway.narrow("escalated", ",".join(t.reasons))
        r = self._loop.run(gateway, redacted, fixed, history)
        handed = r.handed_off
        if t.tier == REVIEW and not handed:
            handed = gateway.call(HANDOFF_TOOL, {"reason": "REVIEW"}).ok
        money = [res.value for _, res in r.results if res.ok and isinstance(res.value, dict) and "approval_id" in res.value]
        checks = tuple({"approval_id": v["approval_id"], "order_id": v.get("order_id"), "amount_minor": v.get("amount_minor"), **v["return_checks"]}
                       for v in money if v.get("return_checks"))
        text = self._unconfirmed[ctx.locale] if r.outcome in UNCONFIRMED else r.text
        return DraftReply(ctx.trace_id, AWAITING_HUMAN, r.outcome, t.tier, text, r.citations, tuple(v["approval_id"] for v in money), handed, r.facts_as_of, checks)
