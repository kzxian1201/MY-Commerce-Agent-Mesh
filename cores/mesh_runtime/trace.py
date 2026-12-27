"""Rebuild what happened to one message from its audit entries alone.

Works on references and codes, so it needs neither the buyer's text nor the stored draft. A message that was
resumed after a crash has several attempts under one trace id; the last one counts.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime

from mesh_contracts.audit import AuditEntry
from mesh_contracts.errors import MeshError

START, END = "support.triage", "support.reply"


@dataclass(frozen=True)
class Replay:
    trace_id: str
    conversation_ref: str | None
    attempts: int
    complete: bool  # False: the process stopped before a draft was stored
    tier: str
    outcome: str | None
    handed_off: bool
    citations: tuple[str, ...]
    approval_ids: tuple[str, ...]
    steps: tuple[tuple[str, str, str | None, int | None], ...]  # (event, outcome, code, duration_ms)
    elapsed_ms: int


def replay(entries: Iterable[AuditEntry]) -> Replay:
    rows = tuple(entries)
    if len({e.trace_id for e in rows}) != 1 or [e.seq for e in rows] != sorted({e.seq for e in rows}):
        raise MeshError("AUDIT_INVALID", "one trace in stored order is needed")
    starts = [i for i, e in enumerate(rows) if e.event == START]
    if not starts:
        raise MeshError("AUDIT_INVALID", "no triage entry")
    if any(e.at is None for e in rows):
        raise MeshError("AUDIT_INVALID", "entries from before 1.1.0 have no time")
    last = rows[starts[-1]:]
    ends = [e for e in last if e.event == END]
    replies = [e for e in last if e.event == "loop.reply" and e.outcome == "allowed"]
    drafts = [e.ref for e in last if e.event == "gateway.refund.draft" and e.outcome == "allowed" and e.ref]
    span = datetime.fromisoformat(last[-1].at) - datetime.fromisoformat(last[0].at)
    return Replay(
        last[0].trace_id, last[0].conversation_ref, len(starts), bool(ends), last[0].ref.split(":")[0], ends[-1].ref if ends else None,
        any(e.event == "gateway.handoff.human" and e.outcome == "allowed" for e in last),
        tuple(filter(None, replies[-1].ref.split(","))) if replies else (), tuple(dict.fromkeys(drafts)),
        tuple((e.event, e.outcome, e.code, e.duration_ms) for e in last), max(0, round(span.total_seconds() * 1000)))
