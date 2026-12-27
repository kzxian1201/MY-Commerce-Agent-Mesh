"""Composition root for the Phase 1 slice. The only place that knows every concrete part."""

from __future__ import annotations

import json
import os
import secrets
from pathlib import Path
from typing import Any

from adapters.channels.simulator import SimulatorChannel
from adapters.embeddings.loopback import LoopbackEmbedder
from adapters.returns_guard.client import CORE_ID, ReturnsGuardCore
from adapters.returns_guard.orders import OrderDirectory
from adapters.store.blobs import FileBlobs
from adapters.store.sqlite import SqliteJournal
from mesh_assets.registry import AssetRegistry, MemoryBlobs
from mesh_contracts.audit import AuditLog
from mesh_contracts.context import ChannelBinding, Clock, ContextIssuer, RequestContext, derive_key, utc_now
from mesh_contracts.journal import MemoryJournal
from mesh_knowledge.core import KnowledgeCore
from mesh_knowledge.semantic import CharNgrams, Embedder, ExemplarSearch, keyword_exemplars
from mesh_products.core import ProductCore
from mesh_runtime.loop import AgentLoop, Limits, Model
from mesh_runtime.packs import Pack, load_pack
from mesh_runtime.quota import Quota
from mesh_runtime.text_guard import normalize
from mesh_support.copilot import SupportCopilot
from mesh_support.core import SupportCore
from mesh_support.memory import ConversationMemory
from mesh_support.queue import DraftReply, ReplyQueue

ROOT = Path(__file__).resolve().parents[1]
ORDERS = json.loads((ROOT / "adapters/returns_guard/synthetic_orders.json").read_text(encoding="utf-8"))


STATE_ENV = "MESH_STATE_DIR"


def embedder_for(name: str) -> Embedder:
    """Another name is the name of a sentence model on this machine. It is only asked if the pack names it."""
    return CharNgrams() if name == CharNgrams.name else LoopbackEmbedder(name, name)


def second_search(pack: Pack) -> ExemplarSearch:
    """The pack's examples and thresholds. They hold for one embedder only, so another one needs its own file."""
    return ExemplarSearch({**pack.search, "exemplars": [*pack.search["exemplars"], *keyword_exemplars(pack.policies)]}, embedder_for(pack.search.get("embedder", "")))


class Slice:
    """State directory: the argument, else the MESH_STATE_DIR variable, else memory only.

    It holds mesh.sqlite (audit, inbox, conversations, handoffs, reply queue, asset records), the folder assets
    (redacted bytes) and returns_guard.sqlite (ledger and approvals, opened by the external core only).
    """

    def __init__(self, pack_id: str = "my", *, state_dir: Path | None = None, clock: Clock = utc_now) -> None:
        if state_dir is None and os.environ.get(STATE_ENV):
            state_dir = Path(os.environ[STATE_ENV])
        self.journal = SqliteJournal(state_dir / "mesh.sqlite") if state_dir else MemoryJournal()
        try:
            self._wire(pack_id, state_dir, clock)
        except BaseException:
            self._close_journal()
            raise

    def _wire(self, pack_id: str, state_dir: Path | None, clock: Clock) -> None:
        self.pack: Pack = load_pack(ROOT / "packs" / pack_id)
        self.master = secrets.token_bytes(32)  # per process; a deployment needs a managed secret
        self.issuer = ContextIssuer(self.master, self.pack.registry, clock=clock)
        self.audit = AuditLog(self.journal, clock)
        self.queue = ReplyQueue(self.journal, self.audit)
        self.memory = ConversationMemory(self.journal, self.queue)
        self.assets = AssetRegistry(self.pack.redactor, self.audit, clock, journal=self.journal,
                                    blobs=FileBlobs(state_dir / "assets") if state_dir else MemoryBlobs())
        shared: dict[str, Any] = {"audit": self.audit, "clock": clock}
        self.support = SupportCore(derive_key(self.master, "support"), journal=self.journal,
                                   redact=lambda t: self.pack.redactor(t).text, **shared)
        self.knowledge = KnowledgeCore(derive_key(self.master, "knowledge"), self.pack.policies, self.pack.promotions,
                                       normalize=normalize, screen=self.pack.screener,
                                       second=second_search(self.pack) if self.pack.search["mode"] == "hybrid" else None, **shared)
        self.orders = OrderDirectory(ORDERS)
        self.products = ProductCore(derive_key(self.master, "products"), self.pack.products, self.pack.epp, bought=self.orders.bought, **shared)
        self.returns_guard = ReturnsGuardCore(
            derive_key(self.master, CORE_ID), pack_id=pack_id, orders=self.orders,
            store=state_dir / "returns_guard.sqlite" if state_dir else None,
            journal=self.journal, window_days=self.knowledge.window_days, needs_person=self.knowledge.needs_person,
            terms_confirmed=self.knowledge.terms_confirmed,
            channel_map={c["channel_id"]: c["external_ids"][CORE_ID] for c in self.pack.channels}, **shared)
        self.cores = (self.support, self.knowledge, self.products, self.returns_guard)

    def channel(self, binding: ChannelBinding, secret: bytes) -> SimulatorChannel:
        self.orders.connect(binding, secret)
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
                              triage=self.pack.triage, fixed_replies=self.pack.fixed_replies, unconfirmed_replies=self.pack.unconfirmed_replies, audit=self.audit, queue=self.queue,
                              draft_policy=self.pack.draft_policy, memory=self.memory)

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
