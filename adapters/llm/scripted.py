"""Deterministic stand-in for a model provider. It proves plumbing and guards, not model quality."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

from mesh_contracts.port import ToolSpec
from mesh_runtime.loop import ModelStep

Script = Iterable[ModelStep | Callable[[list[dict[str, Any]], tuple[ToolSpec, ...]], ModelStep]]


class ScriptedModel:
    def __init__(self, steps: Script) -> None:
        self._steps = list(steps)
        self.seen: list[tuple[list[dict[str, Any]], tuple[str, ...]]] = []

    def next_step(self, messages: list[dict[str, Any]], tools: tuple[ToolSpec, ...]) -> ModelStep:
        self.seen.append((messages, tuple(t.name for t in tools)))
        step = self._steps.pop(0)
        return step(messages, tools) if callable(step) else step
