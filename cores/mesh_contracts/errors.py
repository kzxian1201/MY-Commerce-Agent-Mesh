"""Typed error with a registered, machine-readable code."""

from __future__ import annotations

import json
from pathlib import Path

CONTRACTS_DIR = Path(__file__).resolve().parents[2] / "contracts"
ERROR_CODES: dict[str, str] = json.loads((CONTRACTS_DIR / "errors.json").read_text(encoding="utf-8"))


class MeshError(Exception):
    def __init__(self, code: str, detail: str = "") -> None:
        if code not in ERROR_CODES:
            raise ValueError(f"unregistered error code {code!r}")
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code
        self.detail = detail  # for logs only; never returned across a core boundary
