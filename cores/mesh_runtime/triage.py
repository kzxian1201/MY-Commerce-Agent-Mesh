"""Deterministic triage before any model call. Triage only narrows; it never grants anything.

high    no model call, fixed reply, handoff
review  read and handoff tools only, always handed off
normal  no extra restriction
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass

from mesh_runtime.text_guard import normalize, to_minor

HIGH, REVIEW, NORMAL = "high", "review", "normal"


@dataclass(frozen=True)
class TriageResult:
    tier: str
    reasons: tuple[str, ...]
    policy_version: str


class Triage:
    def __init__(self, high: Mapping[str, list[re.Pattern[str]]], review: Mapping[str, list[re.Pattern[str]]],
                 amount: list[re.Pattern[str]], *, high_value_minor: int, exponent: int, policy_version: str) -> None:
        self._high, self._review, self._amount = high, review, amount
        self._limit, self._exp, self._version = high_value_minor, exponent, policy_version

    def __call__(self, text: str) -> TriageResult:
        norm = normalize(text)
        high = {k for k, ps in self._high.items() if any(p.search(norm) for p in ps)}
        amounts = [to_minor(m.group(1), self._exp) for p in self._amount for m in p.finditer(norm)]
        if any(a is not None and a >= self._limit for a in amounts):
            high.add("HIGH_VALUE")
        if high:
            return TriageResult(HIGH, tuple(sorted(high)), self._version)
        review = {k for k, ps in self._review.items() if any(p.search(norm) for p in ps)}
        return TriageResult(REVIEW if review else NORMAL, tuple(sorted(review)), self._version)
