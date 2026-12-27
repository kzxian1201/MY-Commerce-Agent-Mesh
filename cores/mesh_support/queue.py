"""Reply queue: drafts that wait for a person. One entry per inbound message, decided once.

This is about sending text. Refund approvals live in the core that owns the money and are only
referenced here by id.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from mesh_contracts.audit import AuditLog
from mesh_contracts.context import RequestContext
from mesh_contracts.errors import MeshError
from mesh_contracts.journal import Journal, MemoryJournal

AWAITING_HUMAN = "awaiting_human_send"  # the only status a draft is created with: nothing here sends
DECISIONS = ("handled", "discarded")
UNVERIFIED = {"seal_status_verified": False, "activation_status": "unknown", "evidence": "buyer_words_only", "channel_terms_confirmed": False}
STAFF = ("agent", "finance_approver", "owner")


@dataclass(frozen=True)
class DraftReply:
    trace_id: str
    status: str
    outcome: str
    tier: str
    text: str
    citations: tuple[str, ...]
    approval_ids: tuple[str, ...]  # money drafts waiting in the approver queue of the owning core
    handed_off: bool
    facts_as_of: tuple[str, ...] = ()  # when price and stock were looked up; check again before sending an old draft
    return_checks: tuple[dict[str, Any], ...] = ()  # one per money draft: what nobody has verified yet


class ReplyQueue:
    def __init__(self, journal: Journal | None = None, audit: AuditLog | None = None) -> None:
        self._journal, self._audit = journal or MemoryJournal(), audit or AuditLog()

    def _row(self, ctx: RequestContext, trace_id: str) -> dict | None:
        row = self._journal.get("reply", trace_id)
        return row if row and (row["tenant_id"], row["shop_id"]) == (ctx.tenant_id, ctx.shop_id) else None

    @staticmethod
    def _draft(row: dict) -> DraftReply:
        d = row["draft"]
        return DraftReply(**{**d, "citations": tuple(d["citations"]), "approval_ids": tuple(d["approval_ids"]),
                             "facts_as_of": tuple(d.get("facts_as_of", ())),
                             # A draft stored before this field existed was not checked either.
                             "return_checks": tuple(d.get("return_checks", ({**UNVERIFIED, "approval_id": a} for a in d["approval_ids"])))})

    def get(self, ctx: RequestContext, trace_id: str) -> DraftReply | None:
        row = self._row(ctx, trace_id)
        return self._draft(row) if row else None

    def put(self, ctx: RequestContext, draft: DraftReply) -> DraftReply:
        """Store the draft, or return the one already stored for this message."""
        self._journal.append("reply", {"tenant_id": ctx.tenant_id, "shop_id": ctx.shop_id, "actor_id": ctx.actor_id,
                                       "draft": asdict(draft)}, draft.trace_id)
        stored = self.get(ctx, draft.trace_id)
        if stored is None:
            raise MeshError("SCOPE_NOT_FOUND")
        return stored

    def handled_text(self, ctx: RequestContext, trace_id: str) -> str | None:
        """The drafted text, if a person marked the draft as handled."""
        row, decision = self._row(ctx, trace_id), self._journal.get("reply.decision", trace_id)
        return self._draft(row).text if row and decision and decision["decision"] == "handled" else None

    def pending(self, ctx: RequestContext) -> tuple[DraftReply, ...]:
        return tuple(self._draft(r) for r in self._journal.read("reply")
                     if (r["tenant_id"], r["shop_id"]) == (ctx.tenant_id, ctx.shop_id)
                     and self._journal.get("reply.decision", r["draft"]["trace_id"]) is None)

    def decide(self, ctx: RequestContext, trace_id: str, decision: str) -> None:
        """Record what a person did with a draft. The actor that wrote the draft cannot decide it."""
        row = self._row(ctx, trace_id)
        if row is None:
            raise MeshError("SCOPE_NOT_FOUND")
        if ctx.role not in STAFF or ctx.actor_id == row["actor_id"]:
            self._audit.record(ctx, "reply.decide", "denied", "SCOPE_ROLE_DENIED", trace_id)
            raise MeshError("SCOPE_ROLE_DENIED")
        if decision not in DECISIONS:
            raise MeshError("QUEUE_BAD_DECISION")
        if not self._journal.append("reply.decision", {"decision": decision, "actor_id": ctx.actor_id}, trace_id):
            raise MeshError("QUEUE_ALREADY_DECIDED")
        self._audit.record(ctx, "reply.decide", "allowed", None, f"{trace_id}:{decision}")
