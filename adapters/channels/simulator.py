"""Simulated channel connector with a durable inbox. No real channel API is integrated.

Order of checks: signature over the raw bytes, then parsing, scope keys, schema, deduplication.

A message is recorded before it is processed and marked done afterwards. One that was accepted but
not finished (crash) comes back from `pending()` with its original trace id, so every idempotency
key derived from that trace is the same on the second attempt.

The inbox holds redacted text. Message ids and bodies are stored as keyed digests, because a plain
digest of a short message or phone number can be guessed. Changing the channel secret therefore
resets deduplication.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import threading
from collections.abc import Callable
from typing import Any

from mesh_contracts.context import ChannelBinding, ContextIssuer, RequestContext, reject_reserved, subject_ref
from mesh_contracts.errors import MeshError
from mesh_contracts.journal import Journal
from mesh_contracts.schema import problems

ASSISTANT_ACTOR = "assistant"
Accepted = tuple[dict[str, Any], RequestContext]


def sign(secret: bytes, raw: bytes) -> str:
    return hmac.new(secret, raw, hashlib.sha256).hexdigest()


class SimulatorChannel:
    def __init__(self, binding: ChannelBinding, secret: bytes, issuer: ContextIssuer, journal: Journal,
                 redact: Callable[[str], Any]) -> None:
        self._binding, self._secret, self._issuer = binding, secret, issuer
        self._journal, self._redact = journal, redact
        self._scope = [binding.tenant_id, binding.shop_id, binding.channel_id]
        self._active: dict[str, str] = {}  # trace id -> inbox key, for messages being processed now
        self._lock = threading.Lock()

    def _digest(self, label: str, data: bytes) -> str:
        return sign(self._secret, "\0".join(["inbox", label, *self._scope, ""]).encode() + data)

    def refs(self, external_buyer_id: str | None, external_conversation_id: str) -> dict[str, str | None]:
        """Server-side names for the buyer and the conversation. The external ids are not stored."""
        return {"buyer_ref": subject_ref(self._secret, "br", self._binding, external_buyer_id) if external_buyer_id else None,
                "conversation_ref": subject_ref(self._secret, "cv", self._binding, external_conversation_id)}

    def _mint(self, refs: dict[str, str | None], trace_id: str | None = None) -> RequestContext:
        return self._issuer.mint(self._binding, actor_id=ASSISTANT_ACTOR, role="agent", trace_id=trace_id, **refs)

    def receive(self, raw: bytes, signature: str) -> Accepted | None:
        """Return (envelope, context), or None for a message that is done or being processed."""
        if not hmac.compare_digest(sign(self._secret, raw).encode(), signature.encode()):
            raise MeshError("CHANNEL_BAD_SIGNATURE")
        try:
            env = json.loads(raw.decode("utf-8"))
        except ValueError:
            raise MeshError("ENVELOPE_INVALID") from None
        reject_reserved(env)
        errs = problems("inbound-envelope", env)
        if errs:
            raise MeshError("ENVELOPE_INVALID", "; ".join(errs))
        key, body = self._digest("id", env["external_message_id"].encode()), self._digest("body", raw)
        refs = self.refs(env.get("external_buyer_id"), env["external_conversation_id"])
        with self._lock:
            row = self._journal.get("inbox", key)
            if row is None:
                ctx = self._mint(refs)
                self._journal.append("inbox", {"key": key, "body": body, "scope": self._scope, "trace_id": ctx.trace_id, **refs,
                                               "text": self._redact(env["text"]).text}, key)
            else:
                if row["body"] != body:
                    raise MeshError("CHANNEL_ID_REUSED")
                if row["trace_id"] in self._active or self._journal.get("inbox.done", key):
                    return None
                ctx = self._mint(refs, row["trace_id"])
            self._active[ctx.trace_id] = key
        return env, ctx

    def pending(self) -> list[Accepted]:
        """Messages accepted earlier and never finished. Only the redacted text is left of them."""
        out = []
        with self._lock:
            for row in self._journal.read("inbox"):
                if row["scope"] == self._scope and row["trace_id"] not in self._active and not self._journal.get("inbox.done", row["key"]):
                    self._active[row["trace_id"]] = row["key"]
                    refs = {k: row.get(k) for k in ("buyer_ref", "conversation_ref")}  # absent in rows written before 1.1.0
                    out.append(({"text": row["text"]}, self._mint(refs, row["trace_id"])))
        return out

    def finish(self, ctx: RequestContext, *, done: bool) -> None:
        """done=True closes the message for good; done=False gives it back to `pending()`."""
        with self._lock:
            key = self._active[ctx.trace_id]
            if done:
                self._journal.append("inbox.done", {"trace_id": ctx.trace_id}, key)
            del self._active[ctx.trace_id]
