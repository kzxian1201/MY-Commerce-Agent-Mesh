"""Bounded agent loop. Every way out except a checked reply ends in a fixed reply plus handoff.

A reply that no tool result supports ends in one of three ways:
  NO_TOOL_CALLED   the model answered without calling a tool, also after one reminder
  NO_RESULT_FOUND  every tool call worked, but nothing was found to rely on
  POLICY_UNSURE    a policy was found only through the model's wording, not through the buyer's
  LOOKUP_FAILED    at least one call failed, so nothing is known about what exists

Limits: steps, total wall clock, single model call, single tool call (gateway), denied calls.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any, Protocol

from mesh_contracts.context import RequestContext
from mesh_contracts.errors import MeshError
from mesh_contracts.port import ToolResult, ToolSpec
from mesh_runtime.bounded import BoundedTimeout, run_bounded
from mesh_runtime.gateway import ToolGateway
from mesh_runtime.text_guard import ClaimChecker, Redactor

HANDOFF_TOOL = "handoff.human"
POLICY_TOOL = "policy.lookup"
# A person asks the buyer, drafts it or makes an exception. The model gets no second guess.
FINAL_REFUSALS = ("DRAFT_AMOUNT_UNSTATED", "RETURN_WINDOW_CLOSED", "RETURN_WINDOW_UNKNOWN", "RETURN_NEEDS_PERSON")
_UNSAFE = re.compile(r"[^A-Za-z0-9@._:,/|+?=-]")  # a provider chooses its model names; the trace takes references only


@dataclass(frozen=True)
class ToolCall:
    name: str
    args: Any


@dataclass(frozen=True)
class ModelStep:
    """Either tool calls, or a final reply with the refs it relies on."""

    model_id: str
    calls: tuple[ToolCall, ...] = ()
    reply: str | None = None
    citations: tuple[str, ...] = ()


class Model(Protocol):
    def next_step(self, messages: list[dict[str, Any]], tools: tuple[ToolSpec, ...]) -> ModelStep: ...


@dataclass(frozen=True)
class Limits:
    max_steps: int = 6
    max_seconds: float = 60.0
    model_call_seconds: float = 30.0
    max_denials: int = 3


@dataclass(frozen=True)
class LoopResult:
    outcome: str  # "REPLY" or the reason for the handoff
    text: str
    citations: tuple[str, ...] = ()
    handed_off: bool = False
    model_ids: tuple[str, ...] = ()
    results: tuple[tuple[str, ToolResult], ...] = field(default=(), repr=False)
    facts_as_of: tuple[str, ...] = ()  # "source time" of facts that can change after the draft was written


def _policy_doubt(name: str, r: ToolResult) -> str | None:
    """A policy question without a sure answer ends at once. Nothing the model could add would be based on a policy."""
    if name != POLICY_TOOL or not r.ok or not isinstance(r.value, dict):
        return None
    return {"none": "NO_RESULT_FOUND", "query_only": "POLICY_UNSURE", "unsure": "POLICY_UNSURE"}.get(r.value.get("match", ""))


def _evidence(results: list[ToolResult]) -> list[str]:
    """What the results prove, each fact tied to the article it is about."""
    return [e if r.subject is None else f"{e}#{r.subject}" for r in results for e in r.evidence]


def _cited_texts(results: list[ToolResult], citations: tuple[str, ...]) -> list[str]:
    """Texts of the returned documents that the reply cites."""
    docs = [d for r in results if isinstance(r.value, dict) for d in r.value.get("documents", ())]
    return [d["text"] for d in docs if d["ref"] in citations]


class AgentLoop:
    def __init__(self, model: Model, *, claims: ClaimChecker, redactor: Redactor, take_quota: Callable[[RequestContext], None],
                 limits: Limits = Limits(), timer: Callable[[], float] = time.monotonic) -> None:
        self._model, self._claims, self._redactor = model, claims, redactor
        self._take_quota, self._limits, self._timer = take_quota, limits, timer

    def run(self, gateway: ToolGateway, text: str, fallback: str, history: Iterable[dict[str, Any]] = ()) -> LoopResult:
        """`history` holds earlier messages of the conversation. Only what the buyer wrote in them counts as a source."""
        lim, deadline = self._limits, self._timer() + self._limits.max_seconds
        messages: list[dict[str, Any]] = [*history, {"role": "buyer", "content": text}]
        said = [m["content"] for m in messages if m["role"] == "buyer"]
        results: list[tuple[str, ToolResult]] = []
        model_ids: list[str] = []
        denials, corrected = 0, False

        def stop(reason: str) -> LoopResult:
            handed = any(n == HANDOFF_TOOL and r.ok for n, r in results) or gateway.call(HANDOFF_TOOL, {"reason": reason}).ok
            gateway.audit.record(gateway.ctx, "loop.stop", "info", None, reason)
            return LoopResult(reason, fallback, (), handed, tuple(model_ids), tuple(results))

        for _ in range(lim.max_steps):
            left = deadline - self._timer()
            if left <= 0:
                return stop("TIMEOUT")
            began = time.monotonic()
            try:
                self._take_quota(gateway.ctx)
                snapshot, tools = [dict(m) for m in messages], gateway.visible_tools()
                step = run_bounded(lambda: self._model.next_step(snapshot, tools), min(left, lim.model_call_seconds))
                if not isinstance(step, ModelStep) or not step.model_id:
                    raise MeshError("MODEL_ID_MISSING")
            except BoundedTimeout:
                return stop("TIMEOUT")
            except MeshError as e:
                return stop(e.code)
            except Exception:  # noqa: BLE001 - provider errors are not shown to anyone but operators
                return stop("MODEL_ERROR")
            model_ids.append(step.model_id)
            gateway.audit.record(gateway.ctx, "model.call", "info", None, _UNSAFE.sub("_", step.model_id)[:200],
                                 duration_ms=round((time.monotonic() - began) * 1000))

            if step.reply is not None:
                reason, detail = self._reply_problem(step, results, said)
                if reason:
                    gateway.audit.record(gateway.ctx, "loop.reply", "denied", reason, detail)
                    if reason == "NO_TOOL_CALLED" and not corrected:
                        # An answer before any lookup is never used. The model may do the lookup once; then it is over.
                        corrected = True
                        messages.append({"role": "notice", "code": reason})
                        continue
                    return stop(reason)
                if gateway.facts_changed(budget_s=max(0.0, deadline - self._timer())):
                    return stop("FACT_CHANGED")
                gateway.audit.record(gateway.ctx, "loop.reply", "allowed", None, ",".join(step.citations))
                return LoopResult("REPLY", self._redactor(step.reply).text, step.citations, False, tuple(model_ids), tuple(results),
                                  gateway.facts_as_of())
            if not step.calls:
                return stop("MODEL_ERROR")
            for call in step.calls:
                left = deadline - self._timer()
                if left <= 0:
                    return stop("TIMEOUT")
                r = gateway.call(call.name, call.args, budget_s=left)
                results.append((call.name, r))
                if r.code == "TOOL_OUTCOME_UNKNOWN":
                    return stop("TOOL_OUTCOME_UNKNOWN")  # never retried; a human resolves it
                if r.code in FINAL_REFUSALS:
                    return stop(r.code)
                if doubt := _policy_doubt(call.name, r):
                    return stop(doubt)
                if call.name == HANDOFF_TOOL and r.ok:
                    return stop("HANDOFF")
                denials += not r.ok
                if denials >= lim.max_denials:
                    return stop("GUARD_TRIPPED")
                messages.append({"role": "tool", "name": call.name if r.code != "TOOL_UNKNOWN" else "?", "args": call.args, "ok": r.ok,
                                 "code": r.code, "value": r.value, "refs": list(r.refs)})
        return stop("STEP_CAP")

    def _reply_problem(self, step: ModelStep, results: list[tuple[str, ToolResult]], said: list[str]) -> tuple[str | None, str]:
        """(outcome, names of the rules that fired). The reply itself is never written to the audit."""
        ok = [r for _, r in results if r.ok]
        if not step.reply or not step.reply.strip():
            return "MODEL_ERROR", "EMPTY_REPLY"
        if not any(r.refs or r.evidence for r in ok):
            return ("NO_TOOL_CALLED" if not results else "NO_RESULT_FOUND" if len(ok) == len(results) else "LOOKUP_FAILED"), ""
        citable = {ref for r in ok for ref in r.refs}
        if not set(step.citations) <= citable:
            return "BAD_CITATION", ""
        if citable and not step.citations:
            return "UNCITED", ""
        fired = list(self._claims(step.reply, _evidence(ok), "\n".join(said), _cited_texts(ok, step.citations)))
        if self._claims.unsourced_amounts(step.reply, [*said, *(r.value for r in ok)]):
            fired.append("AMOUNT_UNSOURCED")
        return ("UNVERIFIED_CLAIM", ",".join(fired)) if fired else (None, "")
