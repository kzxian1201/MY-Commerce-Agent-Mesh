"""Tool declarations and the one entry point every core exposes.

CorePort.call repeats the gateway's checks inside each core, so a core stays safe if it is ever
called directly or moved to another process.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

from mesh_contracts.audit import AuditLog
from mesh_contracts.context import Clock, RequestContext, reject_reserved, utc_now, verify_token
from mesh_contracts.errors import MeshError
from mesh_contracts.schema import SchemaError, check_schema, problems, validate


@dataclass(frozen=True)
class ToolSpec:
    name: str
    version: str
    core_id: str
    description: str
    risk_tier: str
    model_exposable: bool
    roles: tuple[str, ...]
    phases: tuple[str, ...]
    args_schema: dict[str, Any]
    timeout_ms: int
    on_timeout: str
    needs_buyer: bool = False

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> ToolSpec:
        errs = problems("tool-spec", raw)
        if errs:
            raise MeshError("TOOL_SPEC_INVALID", "; ".join(errs))
        args = raw["args_schema"]
        try:
            check_schema(args)
        except SchemaError as e:
            raise MeshError("TOOL_SPEC_INVALID", str(e)) from None
        if args.get("type") != "object" or args.get("additionalProperties") is not False:
            raise MeshError("TOOL_SPEC_INVALID", "args_schema must be a closed object")
        try:
            reject_reserved(args.get("properties", {}))
        except MeshError:
            raise MeshError("TOOL_SPEC_INVALID", "args_schema declares a scope field") from None
        return cls(**{**raw, "roles": tuple(raw["roles"]), "phases": tuple(raw["phases"])})

    def exposed_to(self, ctx: RequestContext) -> bool:
        return self.risk_tier != "execute" and self.model_exposable and ctx.role in self.roles and ctx.phase in self.phases


@dataclass(frozen=True)
class ToolResult:
    ok: bool
    code: str | None = None
    value: Any = None
    refs: tuple[str, ...] = ()  # citable sources, e.g. "policy-id@version"
    evidence: tuple[str, ...] = ()  # facts this result proves, e.g. "refund.succeeded"
    subject: str | None = None  # the one article the evidence is about; None if it is not about an article


Handler = Callable[[RequestContext, dict[str, Any]], ToolResult]


class CorePort:
    buyer_text_tools: frozenset[str] = frozenset()  # tools that also get the buyer's own (redacted) words from the gateway

    volatile_tools: frozenset[str] = frozenset()  # results that can change within minutes; their value names the time as `as_of`

    def __init__(self, core_id: str, key: bytes, specs: Iterable[dict[str, Any]], *,
                 audit: AuditLog | None = None, clock: Clock = utc_now) -> None:
        self.core_id = core_id
        self.audit = audit or AuditLog()
        self._key, self._clock = key, clock
        self.tools: dict[str, ToolSpec] = {}
        for raw in specs:
            spec = ToolSpec.from_dict(raw)
            if spec.core_id != core_id or spec.name in self.tools:
                raise MeshError("TOOL_SPEC_INVALID", spec.name)
            self.tools[spec.name] = spec

    def call(self, token: str, name: str, args: Any, *, buyer_text: str = "") -> ToolResult:
        ctx: RequestContext | None = None
        start = time.monotonic()
        # Unverified names are not logged verbatim: they are caller-controlled text.
        action = f"tool.{name}" if isinstance(name, str) and name in self.tools else "tool.?"
        try:
            ctx = verify_token(token, self._key, self.core_id, self._clock())
            if action == "tool.?":
                raise MeshError("TOOL_UNKNOWN")
            spec = self.tools[name]
            if not spec.exposed_to(ctx):
                raise MeshError("TOOL_NOT_EXPOSED")
            if spec.needs_buyer and (ctx.buyer_ref is None or ctx.conversation_ref is None):
                raise MeshError("SCOPE_BUYER_UNKNOWN")
            reject_reserved(args)
            if validate(args, spec.args_schema):
                raise MeshError("TOOL_BAD_ARGS")
            if name in self.buyer_text_tools:  # added after validation: the closed schema refuses it as a model argument
                args = {**args, "buyer_text": buyer_text}
            result = self._dispatch(ctx, token, name, args)
        except MeshError as e:
            result = ToolResult(False, e.code)
        except Exception:  # noqa: BLE001 - internal text must not reach the model or the caller
            result = ToolResult(False, "TOOL_FAILED")
        self.audit.record(ctx, action, "allowed" if result.ok else "denied", result.code,
                          duration_ms=round((time.monotonic() - start) * 1000))
        return result

    def _dispatch(self, ctx: RequestContext, token: str, name: str, args: dict[str, Any]) -> ToolResult:
        raise NotImplementedError
