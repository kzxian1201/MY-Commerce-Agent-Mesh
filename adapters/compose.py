"""Composition root for the Phase 1 slice. The only place that knows every concrete part."""

from __future__ import annotations

import json
import os
import secrets
from pathlib import Path
from typing import Any

from adapters.channels.simulator import SimulatorChannel
from adapters.returns_guard.client import CORE_ID, ReturnsGuardCore
from adapters.store.sqlite import SqliteJournal
from mesh_contracts.audit import AuditLog
from mesh_contracts.context import ChannelBinding, Clock, ContextIssuer, RequestContext, derive_key, utc_now
from mesh_contracts.journal import MemoryJournal
from mesh_knowledge.core import KnowledgeCore
from mesh_runtime.loop import AgentLoop, Limits, Model
from mesh_runtime.packs import Pack, load_pack
from mesh_runtime.quota import Quota
from mesh_runtime.text_guard import normalize
from mesh_support.copilot import SupportCopilot
from mesh_support.core import SupportCore
from mesh_support.queue import DraftReply, ReplyQueue

ROOT = Path(__file__).resolve().parents[1]
ORDERS = json.loads((ROOT / "adapters/returns_guard/synthetic_orders.json").read_text(encoding="utf-8"))


STATE_ENV = "MESH_STATE_DIR"


class Slice:
    """State directory: the argument, else the MESH_STATE_DIR variable, else memory only.

    It holds two files with one owner each: mesh.sqlite (audit, inbox, handoffs, reply queue) and
    returns_guard.sqlite (ledger and approvals, opened by the external core only).
    """

    def __init__(self, pack_id: str = "my", *, state_dir: Path | None = None, clock: Clock = utc_now) -> None:
        if state_dir is None and os.environ.get(STATE_ENV):
            state_dir = Path(os.environ[STATE_ENV])
        self.journal = SqliteJournal(state_dir / "mesh.sqlite") if state_dir else MemoryJournal()
        try:
            self._wire(pack_id, state_dir / "returns_guard.sqlite" if state_dir else None, clock)
        except BaseException:
            self._close_journal()
            raise

    def _wire(self, pack_id: str, store: Path | None, clock: Clock) -> None:
        self.pack: Pack = load_pack(ROOT / "packs" / pack_id)
        self.master = secrets.token_bytes(32)  # per process; a deployment needs a managed secret
        self.issuer = ContextIssuer(self.master, self.pack.registry, clock=clock)
        self.audit = AuditLog(self.journal)
        self.queue = ReplyQueue(self.journal, self.audit)
        shared: dict[str, Any] = {"audit": self.audit, "clock": clock}
        self.support = SupportCore(derive_key(self.master, "support"), journal=self.journal,
                                   redact=lambda t: self.pack.redactor(t).text, **shared)
        self.knowledge = KnowledgeCore(derive_key(self.master, "knowledge"), self.pack.policies, self.pack.promotions,
                                       normalize=normalize, screen=self.pack.screener, **shared)
        self.returns_guard = ReturnsGuardCore(
            derive_key(self.master, CORE_ID), pack_id=pack_id, orders=ORDERS, store=store,
            channel_map={c["channel_id"]: c["external_ids"][CORE_ID] for c in self.pack.channels}, **shared)
        self.cores = (self.support, self.knowledge, self.returns_guard)

    def channel(self, binding: ChannelBinding, secret: bytes) -> SimulatorChannel:
        return SimulatorChannel(binding, secret, self.issuer, self.journal, self.pack.redactor)

    def handle(self, channel: SimulatorChannel, copilot: SupportCopilot, raw: bytes, signature: str) -> DraftReply | None:
        """One inbound message to one stored draft. None if it was already handled."""
        got = channel.receive(raw, signature)
        return self._process(channel, copilot, *got) if got else None

    def resume(self, channel: SimulatorChannel, copilot: SupportCopilot) -> list[DraftReply]:
        """Finish messages that an earlier run accepted but did not complete."""
        return [self._process(channel, copilot, env, ctx) for env, ctx in channel.pending()]

    @staticmethod
    def _process(channel: SimulatorChannel, copilot: SupportCopilot, env: dict[str, Any], ctx: RequestContext) -> DraftReply:
        done = False
        try:
            draft = copilot.draft(ctx, env["text"])
            done = True
            return draft
        finally:
            channel.finish(ctx, done=done)

    def copilot(self, model: Model, *, quota: Quota, limits: Limits = Limits()) -> SupportCopilot:
        loop = AgentLoop(model, claims=self.pack.claims, redactor=self.pack.redactor, take_quota=quota.take, limits=limits)
        return SupportCopilot(issuer=self.issuer, cores=self.cores, loop=loop, redactor=self.pack.redactor,
                              triage=self.pack.triage, fixed_replies=self.pack.fixed_replies, audit=self.audit, queue=self.queue,
                              draft_policy=self.pack.draft_policy)

    def _close_journal(self) -> None:
        if isinstance(self.journal, SqliteJournal):
            self.journal.close()

    def close(self) -> None:
        self.returns_guard.close()
        self._close_journal()

    def __enter__(self) -> Slice:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
