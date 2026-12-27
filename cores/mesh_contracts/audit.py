"""Append-only audit trail over a journal. It is as durable as the journal it is given.

Every entry obeys contracts/schemas/trace-event: references and codes, no buyer text.
"""

from __future__ import annotations

from dataclasses import dataclass

from mesh_contracts.context import Clock, RequestContext, utc_now
from mesh_contracts.errors import MeshError
from mesh_contracts.journal import Journal, MemoryJournal
from mesh_contracts.schema import problems

STREAM = "audit"
SCHEMA_VERSION = "1.1.0"


@dataclass(frozen=True, slots=True)
class AuditEntry:
    seq: int
    trace_id: str
    tenant_id: str
    shop_id: str
    actor_id: str
    event: str
    outcome: str  # "allowed" | "denied" | "info"
    code: str | None
    ref: str
    at: str | None = None  # None only in entries written before 1.1.0
    duration_ms: int | None = None
    conversation_ref: str | None = None
    schema_version: str = SCHEMA_VERSION


def _entry(seq: int, row: dict) -> AuditEntry:
    if "action" in row:  # written before 1.1.0; it had no time and none is made up
        row = {**row, "event": row["action"], "schema_version": "1.0.0"}
        del row["action"]
    return AuditEntry(seq, **row)


class AuditLog:
    def __init__(self, journal: Journal | None = None, clock: Clock = utc_now) -> None:
        self._journal, self._clock = journal or MemoryJournal(), clock

    def record(self, ctx: RequestContext | None, event: str, outcome: str, code: str | None = None, ref: str = "",
               *, duration_ms: int | None = None) -> None:
        """Raises if the entry is invalid or cannot be stored: an action that cannot be audited must not go on."""
        who = {k: getattr(ctx, k) if ctx else "?" for k in ("trace_id", "tenant_id", "shop_id", "actor_id")}
        row = {"schema_version": SCHEMA_VERSION, **who, "conversation_ref": ctx.conversation_ref if ctx else None, "event": event,
               "outcome": outcome, "code": code, "ref": ref, "at": self._clock().isoformat(), "duration_ms": duration_ms}
        if errs := problems("trace-event", row):
            raise MeshError("AUDIT_INVALID", "; ".join(errs))
        self._journal.append(STREAM, row)

    def entries(self, trace_id: str | None = None) -> tuple[AuditEntry, ...]:
        return tuple(_entry(i, r) for i, r in enumerate(self._journal.read(STREAM), 1)
                     if trace_id is None or r["trace_id"] == trace_id)
