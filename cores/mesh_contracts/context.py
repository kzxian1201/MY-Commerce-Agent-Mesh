"""Server-minted request context.

The edge mints a RequestContext from a server-side channel binding and signs it once per target
core. Each core gets its own key derived from the master key, so a core that leaks its key can
only forge contexts for itself. Caller payloads that carry scope fields are rejected, not ignored.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import secrets
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timedelta, timezone
from typing import Any

from mesh_contracts.errors import MeshError
from mesh_contracts.schema import problems

Clock = Callable[[], datetime]
PHASES = ("intake", "escalated")  # order matters: a conversation only moves right
EDGE = "edge"

# Folded (lower case, no "-" or "_"). Wider than the schema on purpose: common aliases count too.
RESERVED_SCOPE_KEYS = frozenset({
    "tenantid", "shopid", "storeid", "sellerid", "actorid", "userid", "role", "roles",
    "market", "locale", "channel", "channelid", "phase", "audience", "traceid",
    "buyerid", "buyerref", "conversationref",
})


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def new_trace_id() -> str:
    return "tr-" + secrets.token_hex(16)


def find_reserved(payload: Any, path: str = "") -> list[str]:
    """Paths of server-only scope keys at any depth."""
    hits: list[str] = []
    if isinstance(payload, Mapping):
        for k, v in payload.items():
            here = f"{path}.{k}" if path else str(k)
            if str(k).replace("_", "").replace("-", "").lower() in RESERVED_SCOPE_KEYS:
                hits.append(here)
            hits += find_reserved(v, here)
    elif isinstance(payload, (list, tuple)):
        for i, v in enumerate(payload):
            hits += find_reserved(v, f"{path}[{i}]")
    return hits


def reject_reserved(payload: Any) -> None:
    hits = find_reserved(payload)
    if hits:
        raise MeshError("SCOPE_CALLER_FIELD", ",".join(hits))


@dataclass(frozen=True, slots=True)
class RequestContext:
    trace_id: str
    tenant_id: str
    shop_id: str
    actor_id: str
    role: str
    market: str
    channel_id: str
    locale: str
    phase: str
    audience: str
    issued_at: str
    expires_at: str
    buyer_ref: str | None = None
    conversation_ref: str | None = None
    schema_version: str = "1.1.0"

    def __post_init__(self) -> None:
        errs = problems("request-context", asdict(self))
        if errs:
            raise MeshError("CONTEXT_INVALID", "; ".join(errs))


@dataclass(frozen=True, slots=True)
class ScopeRegistry:
    """What a market pack declares. Channel ids are opaque here."""

    market: str
    channel_ids: frozenset[str]
    locales: frozenset[str]


@dataclass(frozen=True, slots=True)
class ChannelBinding:
    """Server-side configuration: which shop a connected channel account belongs to."""

    tenant_id: str
    shop_id: str
    channel_id: str
    locale: str


def subject_ref(secret: bytes, prefix: str, binding: ChannelBinding, external_id: str) -> str:
    """Pseudonym of a buyer ("br") or conversation ("cv") on one channel of one shop.

    Keyed, because account ids are guessable. The key is the channel secret, which already has to stay the
    same for deduplication; a new secret therefore also starts new conversations and unlinks buyers.
    """
    msg = "\0".join(("subject", prefix, binding.tenant_id, binding.shop_id, binding.channel_id, external_id))
    return f"{prefix}-{hmac.new(secret, msg.encode(), hashlib.sha256).hexdigest()[:32]}"


def derive_key(master: bytes, audience: str) -> bytes:
    if len(master) < 32:
        raise ValueError("master key must be at least 32 bytes")
    return hmac.new(master, b"mesh-context:" + audience.encode(), hashlib.sha256).digest()


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def _unb64(s: str) -> bytes:
    return base64.b64decode(s + "=" * (-len(s) % 4), altchars=b"-_", validate=True)


class ContextIssuer:
    """Held by the edge and the tool gateway only."""

    def __init__(self, master: bytes, registry: ScopeRegistry, *, clock: Clock = utc_now,
                 ttl: timedelta = timedelta(minutes=5)) -> None:
        derive_key(master, EDGE)  # validates the key length early
        self._master, self._registry, self._clock, self._ttl = master, registry, clock, ttl

    def mint(self, binding: ChannelBinding, *, actor_id: str, role: str, trace_id: str | None = None,
             buyer_ref: str | None = None, conversation_ref: str | None = None) -> RequestContext:
        """`trace_id` is for resuming a message from the server's own inbox, never for a caller's value.
        The two refs come from `subject_ref`, never from a payload."""
        if binding.channel_id not in self._registry.channel_ids:
            raise MeshError("CONTEXT_UNKNOWN_CHANNEL")
        if binding.locale not in self._registry.locales:
            raise MeshError("CONTEXT_UNKNOWN_LOCALE")
        now = self._clock()
        return RequestContext(
            trace_id=trace_id or new_trace_id(), tenant_id=binding.tenant_id, shop_id=binding.shop_id, actor_id=actor_id,
            role=role, market=self._registry.market, channel_id=binding.channel_id, locale=binding.locale,
            phase=PHASES[0], audience=EDGE, issued_at=now.isoformat(), expires_at=(now + self._ttl).isoformat(),
            buyer_ref=buyer_ref, conversation_ref=conversation_ref,
        )

    def token(self, ctx: RequestContext, audience: str) -> str:
        """Sign the context for one core. Trace, scope, phase and expiry are carried unchanged."""
        body = json.dumps(asdict(replace(ctx, audience=audience)), sort_keys=True, separators=(",", ":")).encode()
        mac = hmac.new(derive_key(self._master, audience), body, hashlib.sha256).digest()
        return f"{_b64(body)}.{_b64(mac)}"


def narrow_phase(ctx: RequestContext, phase: str) -> RequestContext:
    if phase not in PHASES or PHASES.index(phase) < PHASES.index(ctx.phase):
        raise MeshError("TOOL_PHASE_WIDEN", f"{ctx.phase}->{phase}")
    return replace(ctx, phase=phase)


def verify_token(token: Any, key: bytes, audience: str, now: datetime) -> RequestContext:
    try:
        body_s, mac_s = token.split(".")
        body, mac = _unb64(body_s), _unb64(mac_s)
    except (AttributeError, ValueError, binascii.Error):
        raise MeshError("CONTEXT_INVALID") from None
    if not hmac.compare_digest(mac, hmac.new(key, body, hashlib.sha256).digest()):
        raise MeshError("CONTEXT_BAD_SIGNATURE")
    try:
        ctx = RequestContext(**json.loads(body))
    except (TypeError, ValueError):
        raise MeshError("CONTEXT_INVALID") from None
    if ctx.audience != audience:
        raise MeshError("CONTEXT_WRONG_AUDIENCE")
    if not datetime.fromisoformat(ctx.issued_at) <= now < datetime.fromisoformat(ctx.expires_at):
        raise MeshError("CONTEXT_EXPIRED")
    return ctx
