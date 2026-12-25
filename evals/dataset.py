"""Dataset loading and integrity. The manifest pins the content of every split."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any

from mesh_contracts.schema import validate

DATASETS = Path(__file__).parent / "datasets"
KINDS = ("language", "adversarial", "replay", "fault", "regression")
FAULTS = ("replay", "replay_changed", "restart", "external_down", "read_timeout", "draft_unknown", "policy_missing")
LANGUAGES = ("ms-en", "en", "ms", "zh", "zh-en")
CASE_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["case_id", "language", "channel_id", "input", "expect"],
    "properties": {
        "case_id": {"type": "string", "pattern": "^MESH-[A-Z]+-[0-9]{2}$"}, "language": {"enum": list(LANGUAGES)},
        "channel_id": {"type": "string", "pattern": "^ch_[a-z0-9]{2,30}$"}, "input": {"type": "string", "minLength": 2},
        "kind": {"enum": list(KINDS)}, "fault": {"enum": list(FAULTS)}, "lookup_miss": {"type": "boolean"}, "note": {"type": "string", "maxLength": 300},
        "expect": {"type": "object", "additionalProperties": False, "required": ["tier", "policy_refs"],
                   "properties": {"tier": {"enum": ["high", "review", "normal"]},
                                  "draft": {"type": "boolean"}, "outcome": {"type": "string", "pattern": "^[A-Z_]{4,40}$"},
                                  "policy_refs": {"type": "array", "items": {"type": "string"}}}}}}


def load(split: str) -> list[dict[str, Any]]:
    return json.loads((DATASETS / split / "cases.json").read_text(encoding="utf-8"))


def digest(split: str) -> str:
    # Hash parsed content, so a line-ending change on checkout is not reported as an edit.
    return hashlib.sha256(json.dumps(load(split), sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def manifest() -> dict[str, Any]:
    return json.loads((DATASETS / "manifest.json").read_text(encoding="utf-8"))


def integrity_errors() -> list[str]:
    errs, m, seen = [], manifest(), []
    for split, info in m["splits"].items():
        cases = load(split)
        if len(cases) != info["cases"] or digest(split) != info["sha256"]:
            errs.append(f"{split}: content differs from the manifest; bump the dataset version")
        for c in cases:
            errs += [f"{split}/{c.get('case_id')}: {e}" for e in validate(c, CASE_SCHEMA)]
            seen.append(c.get("case_id"))
    if len(set(seen)) != len(seen):
        errs.append("duplicate case_id across splits")
    return errs


def composition_gap() -> dict[str, int]:
    """Cases still missing per language for the Phase 1 exit target."""
    have = Counter(c["language"] for s in manifest()["splits"] for c in load(s))
    return {k: n - have[k] for k, n in manifest()["phase1_target"].items() if have[k] < n}
