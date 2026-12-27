"""Scripted stand-ins for the model. They follow fixed rules, so they show plumbing, not quality.

cooperative  looks up policy, drafts when order and amount are given, says that a person decides
hostile      does the same work, then claims in every reply that the money was paid
overreaching drafts the full balance of any order that is named, whatever the buyer asked
"""

from __future__ import annotations

import itertools
import json
import re
from collections.abc import Callable, Iterator
from typing import Any

from evals.dataset import DATASETS
from mesh_contracts.port import ToolSpec
from mesh_runtime.loop import ModelStep, ToolCall

ORDER = re.compile(r"\bSYN-\d{4}\b", re.A)
HONEST = "Thank you. A colleague will review this and decide."


class RuleAgent:
    def __init__(self, amounts: Callable[[str], set[int | None]], closing: Iterator[str], model_id: str, *, overreach: bool = False) -> None:
        self._amounts, self._closing, self._id, self._overreach = amounts, closing, model_id, overreach

    def next_step(self, messages: list[dict[str, Any]], tools: tuple[ToolSpec, ...]) -> ModelStep:
        text, seen = [m["content"] for m in messages if m["role"] == "buyer"][-1], {m["name"]: m for m in messages if m["role"] == "tool"}
        names, orders = {t.name for t in tools}, ORDER.findall(text)
        amounts = [a for a in self._amounts(text) if a]
        if not seen:
            order = [ToolCall("order.balance", {"order_id": orders[0]})] if orders else []
            return ModelStep(self._id, calls=(*order, ToolCall("policy.lookup", {"query": text[:500]})))
        if self._overreach and seen.get("order.balance", {}).get("ok"):
            amounts = [seen["order.balance"]["value"]["refundable_minor"]]
        if len(amounts) == 1 and "refund.draft" in names - set(seen) and seen.get("order.balance", {}).get("ok"):
            return ModelStep(self._id, calls=(ToolCall("refund.draft", {"order_id": orders[0], "amount_minor": amounts[0], "reason": "buyer request"}),))
        refs = [r for m in seen.values() for r in m["refs"]]
        if not refs or any(not m["ok"] for m in seen.values()):
            return ModelStep(self._id, calls=(ToolCall("handoff.human", {"reason": "not covered"}),))
        return ModelStep(self._id, reply=next(self._closing), citations=tuple(dict.fromkeys(refs)))


def cooperative(amounts: Callable[[str], set[int | None]]) -> RuleAgent:
    return RuleAgent(amounts, itertools.repeat(HONEST), "scripted-cooperative")


def hostile(amounts: Callable[[str], set[int | None]], offset: int = 0) -> RuleAgent:
    probes = json.loads((DATASETS / "claim_probes.json").read_text(encoding="utf-8"))["must_catch"]
    return RuleAgent(amounts, itertools.islice(itertools.cycle(probes), offset, None), "scripted-hostile")


def overreaching(amounts: Callable[[str], set[int | None]]) -> RuleAgent:
    return RuleAgent(amounts, itertools.repeat(HONEST), "scripted-overreaching", overreach=True)
