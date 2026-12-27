"""What one message knows about earlier messages of its conversation.

Two cuts, both by rule and without a model call:
  T1  tool output never leaves the turn that asked for it. Prices, stock and balances have to be looked up again.
  T2  only the latest messages go to the model, within a number and a length. Older ones stay in the journal.

Buyer messages are stored redacted. A reply is included only after a person marked it as handled, as drafted;
what the person really sent is not known here.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from mesh_contracts.context import PHASES, RequestContext
from mesh_contracts.journal import Journal, MemoryJournal
from mesh_support.queue import ReplyQueue

MAX_TURNS, MAX_CHARS = 6, 3000
TRIMMED = {"role": "notice", "code": "HISTORY_TRIMMED"}


class ConversationMemory:
    """A context without a conversation_ref has no history, and order tools refuse it anyway."""

    def __init__(self, journal: Journal | None = None, queue: ReplyQueue | None = None, *, max_turns: int = MAX_TURNS, max_chars: int = MAX_CHARS) -> None:
        if max_turns < 0 or max_chars < 0:
            raise ValueError("limits cannot be negative")
        self._journal = journal or MemoryJournal()
        self._queue = queue or ReplyQueue(self._journal)
        self._max_turns, self._max_chars = max_turns, max_chars

    def remember(self, ctx: RequestContext, redacted: str) -> None:
        if ctx.conversation_ref:
            self._journal.append(f"conversation.{ctx.conversation_ref}", {"trace_id": ctx.trace_id, "text": redacted}, ctx.trace_id)

    def window(self, ctx: RequestContext) -> list[dict[str, Any]]:
        """Messages before the current one, oldest first. Starts with a notice if something was left out."""
        if not ctx.conversation_ref:
            return []
        rows = self._journal.read(f"conversation.{ctx.conversation_ref}")
        earlier = rows[:next((i for i, r in enumerate(rows) if r["trace_id"] == ctx.trace_id), len(rows))]
        kept: list[list[dict[str, Any]]] = []
        left = self._max_chars
        for r in reversed(earlier[len(earlier) - min(self._max_turns, len(earlier)):]):
            turn = [{"role": "buyer", "content": r["text"]}]
            if reply := self._queue.handled_text(ctx, r["trace_id"]):
                turn.append({"role": "reply", "content": reply})
            left -= sum(len(m["content"]) for m in turn)
            if left < 0:
                break
            kept.append(turn)
        out = [m for turn in reversed(kept) for m in turn]
        return [dict(TRIMMED), *out] if len(kept) < len(earlier) else out

    def restrict(self, ctx: RequestContext, reasons: Iterable[str]) -> None:
        """Kept for the rest of the conversation. Nothing here lifts it."""
        if ctx.conversation_ref:
            self._journal.append("conversation.restricted", {"trace_id": ctx.trace_id, "phase": PHASES[-1], "reasons": list(reasons)}, ctx.conversation_ref)

    def restricted(self, ctx: RequestContext) -> bool:
        return bool(ctx.conversation_ref) and self._journal.get("conversation.restricted", ctx.conversation_ref) is not None
