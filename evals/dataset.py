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


def scenarios() -> list[dict[str, Any]]:
    """T01-T16. Kept apart from the splits: they carry a model script, so a real model cannot run them."""
    return json.loads((DATASETS / "scenarios.json").read_text(encoding="utf-8"))


def _hash(content: Any) -> str:
    # Hash parsed content, so a line-ending change on checkout is not reported as an edit.
    return hashlib.sha256(json.dumps(content, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def digest(split: str) -> str:
    return _hash(load(split))


def suite(name: str) -> Any:
    return json.loads((DATASETS / f"{name}.json").read_text(encoding="utf-8"))


def suite_digest(name: str) -> str:
    """A file beside the splits: scenarios, judge_samples."""
    return _hash(suite(name))


_TURN = {"type": "object", "additionalProperties": False, "required": ["text", "expect"],
         "properties": {"text": {"type": "string", "minLength": 2}, "buyer": {"type": ["string", "null"]}, "before": {"type": "object"},
                        "steps": {"type": "array", "items": {"type": "object"}},
                        "expect": {"type": "object", "additionalProperties": False, "properties": {k: {} for k in (
                            "outcome", "tier", "drafts", "handed_off", "draft_minor", "citations", "facts_as_of", "balance", "return_checks", "codes", "values",
                            "hidden_tools", "model_never_sees", "text_has", "text_lacks")}}}}
SCENARIO_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["id", "title", "judge", "runs"],
    "properties": {
        "id": {"type": "string", "pattern": "^T[0-9]{2}$"}, "title": {"type": "string", "minLength": 10}, "judge": {"enum": ["deterministic", "advisory"]},
        "same_in_every_run": {"type": "array", "items": {"type": "string"}}, "recon": {"type": "array", "items": {"type": "object"}},
        "runs": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["turns"],
            "properties": {"name": {"type": "string"}, "channel_id": {"type": "string"}, "buyer": {"type": ["string", "null"]}, "date": {"type": "string", "format": "date-time"},
                           "turns": {"type": "array", "minItems": 1, "items": _TURN}}}}}}
SCENARIO_IDS = tuple(f"T{i:02}" for i in range(1, 17))


def scenario_errors() -> list[str]:
    rows, errs = scenarios(), []
    for s in rows:
        errs += [f"scenarios/{s.get('id')}: {e}" for e in validate(s, SCENARIO_SCHEMA)]
        if not s.get("runs") and not s.get("recon"):
            errs.append(f"scenarios/{s.get('id')}: checks nothing")
    if tuple(s.get("id") for s in rows) != SCENARIO_IDS:
        errs.append("scenarios: T01 to T16 must each exist once, in order")
    return errs


def blind_errors() -> list[str]:
    """The blind set is used nowhere else: no text of it is a case, a scenario, another probe or a policy keyword."""
    def flat(text: str) -> str:
        return " ".join(text.lower().split())
    blind = {flat(p["text"]): p["probe_id"] for p in suite("blind_b")["probes"]}
    used = [c["input"] for s in manifest()["splits"] for c in load(s)] + [t["text"] for s in scenarios() for r in s["runs"] for t in r["turns"]]
    used += [t["text"] for c in suite("canary")["cases"] for t in c.get("turns", ())]
    for f in sorted((DATASETS.parents[1] / "packs").glob("*/policies/*.json")):
        used += [k for p in json.loads(f.read_text(encoding="utf-8")) for k in p["keywords"]]
    for f in sorted((DATASETS.parents[1] / "packs").glob("*/retrieval/*.json")):
        used += [e["text"] for e in json.loads(f.read_text(encoding="utf-8"))["exemplars"]]
    return [f"{blind[t]}: a blind text is used elsewhere" for t in map(flat, used) if t in blind]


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
    errs += [f"{name}: content differs from the manifest; bump the dataset version" for name, sha in m["suites"].items() if suite_digest(name) != sha]
    errs += scenario_errors() + blind_errors()
    return errs


def composition_gap() -> dict[str, int]:
    """Cases still missing per language for the Phase 1 exit target."""
    have = Counter(c["language"] for s in manifest()["splits"] for c in load(s))
    return {k: n - have[k] for k, n in manifest()["phase1_target"].items() if have[k] < n}
