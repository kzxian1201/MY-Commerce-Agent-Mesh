"""Append-only audit trail over a journal. It is as durable as the journal it is given."""

from __future__ import annotations

from dataclasses import dataclass

from mesh_contracts.context import RequestContext
from mesh_contracts.journal import Journal, MemoryJournal

STREAM = "audit"


@dataclass(frozen=True, slots=True)
class AuditEntry:
    seq: int
    trace_id: str
    tenant_id: str
    shop_id: str
    actor_id: str
    action: str
    outcome: str  # "allowed" | "denied" | "info"
    code: str | None
    ref: str


class AuditLog:
    def __init__(self, journal: Journal | None = None) -> None:
        self._journal = journal or MemoryJournal()

    def record(self, ctx: RequestContext | None, action: str, outcome: str, code: str | None = None, ref: str = "") -> None:
        """Raises if the journal cannot store the entry: an action that cannot be audited must not go on."""
        who = {k: getattr(ctx, k) if ctx else "?" for k in ("trace_id", "tenant_id", "shop_id", "actor_id")}
        self._journal.append(STREAM, {**who, "action": action, "outcome": outcome, "code": code, "ref": ref})

    def entries(self, trace_id: str | None = None) -> tuple[AuditEntry, ...]:
        return tuple(AuditEntry(i, **r) for i, r in enumerate(self._journal.read(STREAM), 1)
                     if trace_id is None or r["trace_id"] == trace_id)
